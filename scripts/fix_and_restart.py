#!/usr/bin/env python3
"""
Windows 一键循环：停 Codex 桌面端 -> 修复会话历史 -> 重启桌面端

会话 rollout 文件在桌面端打开时被独占，改写必须先把进程停掉。

用法
----
    python fix_and_restart.py --aumid "OpenAI.Codex_xxxxxxxx!App"
    python fix_and_restart.py --aumid "..." --fixer fix_tool_order.py
    python fix_and_restart.py --aumid "..." --no-start        # 只停 + 修

如何得到 AUMID
--------------
PowerShell:
    $m = Get-AppxPackage *Codex*; "$($m.PackageFamilyName)!App"
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROCS = ['ChatGPT.exe', 'codex.exe']


def run(cmd):
    return subprocess.run(cmd, capture_output=True)


def alive(names):
    p = run(['tasklist', '/FO', 'CSV', '/NH'])
    out = (p.stdout or b'').decode('mbcs', errors='ignore')
    return [n for n in names if n.lower() in out.lower()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--aumid', default=os.environ.get('CODEX_AUMID'),
                    help='桌面端应用 AUMID，也可用环境变量 CODEX_AUMID')
    ap.add_argument('--fixer', default=os.path.join(HERE, 'fix_tool_order.py'))
    ap.add_argument('--fixer-args', default='--all --fix')
    ap.add_argument('--no-start', action='store_true')
    args = ap.parse_args()

    print('[1/3] 停止 Codex ...')
    for n in PROCS:
        run(['taskkill', '/F', '/IM', n])
    for _ in range(20):
        time.sleep(0.5)
        if not alive(PROCS):
            break
    left = alive(PROCS)
    print('    ' + ('已停止' if not left else '仍在运行: ' + ','.join(left)))

    print('[2/3] 修复会话 ...')
    r = run([sys.executable, args.fixer] + args.fixer_args.split())
    print((r.stdout or b'').decode('utf-8', errors='replace').rstrip())
    if r.returncode != 0:
        print((r.stderr or b'').decode('utf-8', errors='replace')[-800:])

    if args.no_start:
        return
    if not args.aumid:
        print('[3/3] 未提供 --aumid，跳过重启。手动打开 Codex 即可。')
        return

    print('[3/3] 重启 Codex ...')
    subprocess.run(['explorer.exe', 'shell:AppsFolder\\' + args.aumid])
    time.sleep(8)
    up = alive(['ChatGPT.exe'])
    print('    运行中: %s | 进程数: %d' % (bool(up), len(up)))


if __name__ == '__main__':
    main()
