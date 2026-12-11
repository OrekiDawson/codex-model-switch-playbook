"""仅验证已提交快照完整性，不证明规则时效。"""
import hashlib
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent
lock = json.loads((root / 'rules.lock.json').read_text(encoding='utf-8'))
expected = lock.get('sha256', '')
if not re.fullmatch(r'[0-9a-f]{64}', expected):
    raise SystemExit('FAIL: 锁定记录中的快照哈希无效')
actual = hashlib.sha256((root / 'user-rules.md').read_bytes()).hexdigest()
if actual != expected:
    raise SystemExit(f'FAIL: 快照哈希不匹配；预期 {expected}，实际 {actual}')
print(f'PASS: 快照 {lock["version"]} 完整性校验通过，实际哈希 {actual}')
print('规则时效须由授权维护者独立核验并绑定已审核摘要。')
