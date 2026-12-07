#!/usr/bin/env python3
"""
把 Codex 会话历史里记录的模型名统一切换到目标模型。

背景
----
改 config.toml 只影响新会话。续用旧会话时，Codex 会先跑 "pre-sampling compact"，
压缩请求的 model 取自会话状态（world_state / compacted.resume_metadata /
token_usage_record），而不是 config。这些位置仍是旧模型名时，请求会被新 provider
拒绝（如 `model not supported`、`No available channel for model ...`）。

本脚本只替换 key 恰好为 `model` 的结构化字段；对话正文里出现的模型名不会被动。

用法
----
    python migrate_session_model.py <target-model>
    python migrate_session_model.py <target-model> --all     # 含归档会话
    python migrate_session_model.py <target-model> --dry     # 只统计不写入

注意
----
桌面端打开某会话时会独占其 rollout 文件，写入会 PermissionError（原文件安全）。
执行前先退出 Codex 桌面端，改完再打开。
"""
import argparse
import json
import os
import shutil
import sqlite3

HOME = os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex')
DB = os.path.join(HOME, 'state_5.sqlite')


def sweep(obj, target):
    """递归替换 key == 'model' 的字符串值，返回改动数量。"""
    n = 0
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k == 'model' and isinstance(v, str) and v != target:
                obj[k] = target
                n += 1
            else:
                n += sweep(v, target)
    elif isinstance(obj, list):
        for v in obj:
            n += sweep(v, target)
    return n


def rewrite_rollout(path, target, dry):
    tmp = path + '.tmp-migrate'
    changed = 0
    with open(path, 'r', encoding='utf-8', errors='replace') as fin, \
            open(tmp, 'w', encoding='utf-8', newline='') as fout:
        for line in fin:
            if '"model"' not in line:
                fout.write(line)
                continue
            try:
                d = json.loads(line)
            except Exception:
                fout.write(line)
                continue
            n = sweep(d, target)
            if n:
                changed += n
                fout.write(json.dumps(d, ensure_ascii=False) + '\n')
            else:
                fout.write(line)
    if dry or changed == 0:
        os.remove(tmp)
        return changed
    bak = path + '.bak-modelmig'
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
    os.replace(tmp, path)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('target', help='目标模型名，例如 gpt-6.1-terra')
    ap.add_argument('--all', action='store_true', help='包含已归档会话')
    ap.add_argument('--dry', action='store_true', help='只统计不写入')
    args = ap.parse_args()

    if not os.path.exists(DB):
        raise SystemExit('找不到 %s，请确认 CODEX_HOME' % DB)

    con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
    sql = 'select id, rollout_path from threads'
    if not args.all:
        sql += ' where coalesce(archived,0)=0'
    rows = list(con.execute(sql))

    files = hits = total = locked = missing = 0
    for tid, rp in rows:
        p = rp or ''
        if p.startswith('\\\\?\\'):
            p = p[4:]
        if not p or not os.path.exists(p):
            missing += 1
            continue
        files += 1
        try:
            n = rewrite_rollout(p, args.target, args.dry)
        except PermissionError:
            locked += 1
            print('  %-40s 被占用，跳过' % tid)
            continue
        if n:
            hits += 1
            total += n
            print('  %-40s 改写 %d 处' % (tid, n))

    print('\n扫描 %d 个文件 | 命中 %d | 改写 %d 处 | 占用 %d | 缺失 %d'
          % (files, hits, total, locked, missing))
    if args.dry:
        print('（--dry 模式，未写入）')
    if locked:
        print('提示：先退出 Codex 桌面端再重跑')
    con.close()


if __name__ == '__main__':
    main()
