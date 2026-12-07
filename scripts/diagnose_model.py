#!/usr/bin/env python3
"""
诊断：到底是谁在发旧模型名？

读取 Codex 的运行日志库（logs_2.sqlite），把包含 auto-compact / 模型名 的记录打出来。
只读，运行中也能跑。

用法
----
    python diagnose_model.py                     # 看最近的压缩请求
    python diagnose_model.py --like deepseek     # 只看包含该关键字的日志
    python diagnose_model.py --config            # 顺便列出三层配置的实际取值
"""
import argparse
import os
import sqlite3

HOME = os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex')


def show_logs(keyword, limit):
    db = os.path.join(HOME, 'logs_2.sqlite')
    if not os.path.exists(db):
        print('找不到日志库:', db)
        return
    con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
    sql = ("select ts, level, target, feedback_log_body from logs "
           "where feedback_log_body like ? order by id desc limit ?")
    rows = list(con.execute(sql, ('%' + keyword + '%', limit)))
    if not rows:
        print('没有匹配 "%s" 的日志' % keyword)
    for ts, lvl, target, body in reversed(rows):
        i = body.find(keyword)
        seg = body[max(0, i - 180):i + 120] if i >= 0 else body[:300]
        print('--- %s %s %s' % (ts, lvl, target))
        print('   ', seg.replace('\n', ' '))
    con.close()


def show_config():
    targets = [
        ('env CODEX_HOME', os.environ.get('CODEX_HOME', '(未设置)')),
        ('user  config', os.path.join(HOME, 'config.toml')),
        ('proj  config', os.path.join(os.getcwd(), '.codex', 'config.toml')),
    ]
    for name, path in targets:
        if name.startswith('env'):
            print('%-14s %s' % (name, path))
            continue
        print('%-14s %s  %s' % (name, path, '(存在)' if os.path.exists(path) else '(无)'))
        if not os.path.exists(path):
            continue
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                s = line.strip()
                if s.startswith(('model =', 'model_reasoning_effort =',
                                 'model_provider =', 'base_url =',
                                 'model_catalog_json =')):
                    print('                 ', s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--like', default='run_auto_compact')
    ap.add_argument('--limit', type=int, default=8)
    ap.add_argument('--config', action='store_true')
    args = ap.parse_args()

    if args.config:
        show_config()
        print()
    show_logs(args.like, args.limit)


if __name__ == '__main__':
    main()
