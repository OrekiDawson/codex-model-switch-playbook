#!/usr/bin/env python3
"""
修复 Codex 会话历史里"工具调用与输出顺序错乱"的问题。

背景
----
桌面端 followUpQueueMode = "steer"（默认）时，用户可以在工具调用执行中途插话，
这一轮会被 abort，工具输出可能被记录在用户消息之后。历史因此变成：

    function_call(call_X)  ->  user message  ->  function_call_output(call_X)

严格的 OpenAI Responses 兼容服务会拒绝，报：

    No tool output found for tool call call_X.

特征：该轮 300ms 左右秒失败，且每次续轮都复现。

本脚本把落在用户消息之后的输出前移到该用户消息之前，使调用后紧跟其输出。

用法
----
    python fix_tool_order.py                 # 只检查最近一个会话，不修改
    python fix_tool_order.py --fix           # 修复最近一个会话
    python fix_tool_order.py --all           # 检查所有会话
    python fix_tool_order.py --all --fix     # 修复所有会话
    python fix_tool_order.py <session-id前缀> --fix

注意
----
桌面端打开某会话时会独占其 rollout 文件，写入会 PermissionError（原文件安全）。
执行 --fix 前必须先退出 Codex 桌面端，修完再打开。
"""
import argparse
import glob
import json
import os
import shutil
import sys

HOME = os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex')
SESSIONS = os.path.join(HOME, 'sessions')

TOOL_CALL = ('function_call', 'custom_tool_call', 'mcp_tool_call', 'local_shell_call')
TOOL_OUT = ('function_call_output', 'custom_tool_call_output',
            'mcp_tool_call_output', 'local_shell_call_output')


def parse_line(line):
    try:
        d = json.loads(line)
    except Exception:
        return None
    if d.get('type') != 'response_item':
        return None
    p = d.get('payload') or {}
    t = p.get('type')
    return t, (p.get('call_id') or p.get('id')), (p.get('role') if t == 'message' else None)


def analyze(lines):
    ri = []
    for i, line in enumerate(lines):
        r = parse_line(line)
        if r:
            ri.append((i, r[0], r[1], r[2]))

    out_pos = {}
    for idx, (i, t, cid, role) in enumerate(ri):
        if t in TOOL_OUT:
            out_pos.setdefault(cid, idx)

    moves = []
    orphans = []
    tail_guard = max(0, len(lines) - 60)   # 末尾 60 行可能是正在执行中的调用
    for idx, (i, t, cid, role) in enumerate(ri):
        if t not in TOOL_CALL:
            continue
        oi = out_pos.get(cid)
        if oi is None:
            if i < tail_guard:
                orphans.append((i + 1, cid))
            continue
        if oi < idx:
            continue
        msgs = [x for x in ri[idx + 1:oi] if x[1] == 'message' and x[3] == 'user']
        if msgs:
            moves.append((ri[oi][0], msgs[0][0], cid))
    return moves, orphans


def fix(path, lines, moves):
    if not moves:
        return 0
    bak = path + '.bak-toolorder'
    if not os.path.exists(bak):
        shutil.copy2(path, bak)

    # 按"插入位置"分组；同组内保持原有调用顺序（升序）
    by_target = {}
    moved_src = set()
    for out_ln, before_ln, cid in moves:
        if out_ln <= before_ln:
            continue
        by_target.setdefault(before_ln, []).append(out_ln)
        moved_src.add(out_ln)

    new_lines = []
    for i, line in enumerate(lines):
        if i in by_target:
            for out_ln in sorted(by_target[i]):
                new_lines.append(lines[out_ln])
        if i in moved_src and i not in by_target:
            continue
        new_lines.append(line)

    tmp = path + '.tmp-toolorder'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.writelines(new_lines)
    os.replace(tmp, path)
    return len(moved_src)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('session', nargs='?', help='会话 id 前缀（UUID）')
    ap.add_argument('--all', action='store_true', help='扫描所有会话')
    ap.add_argument('--fix', action='store_true', help='实际修改（默认只检查）')
    args = ap.parse_args()

    if args.all:
        files = glob.glob(os.path.join(SESSIONS, '**', '*.jsonl'), recursive=True)
        files.sort(key=os.path.getmtime, reverse=True)
    else:
        pat = (args.session or '*') + '*.jsonl'
        files = glob.glob(os.path.join(SESSIONS, '**', pat), recursive=True)
        if not files:
            sys.exit('找不到匹配的会话文件: ' + pat)
        files.sort(key=os.path.getmtime, reverse=True)
        files = files[:1]

    total_problem = 0
    for path in files:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
        moves, orphans = analyze(lines)
        if not moves and not orphans:
            continue
        total_problem += len(moves)
        print('\n[%s]' % os.path.basename(path))
        for out_ln, before_ln, cid in moves:
            print('   输出@%d 需前移到 用户消息@%d 之前 (cid=%s)' % (out_ln + 1, before_ln + 1, cid))
        for ln, cid in orphans:
            print('   [提示] 调用@%d 完全没有输出 (cid=%s)，通常可忽略' % (ln, cid))
        if args.fix:
            try:
                n = fix(path, lines, moves)
                print('   -> 已修复 %d 处，备份 %s.bak-toolorder' % (n, os.path.basename(path)))
            except PermissionError:
                print('   -> 写入被拒绝：该会话正被 Codex 占用，请先退出桌面端再重试')
        else:
            print('   -> 未修改（加 --fix 才会写入）')

    if total_problem == 0:
        print('未发现调用/输出错序问题')
    elif not args.fix:
        print('\n共 %d 处待修复；确认后加 --fix 执行（需先退出 Codex）' % total_problem)


if __name__ == '__main__':
    main()
