"""发布页主口径一致性检查：页面里的 19.2 主口径必须等于 verdict 的切片局数。"""
import json, re, sys
from pathlib import Path

PAGES = ['index.html', 'collect.html', 'quality.html', 'portal.html']

def main_n(root='.'):
    root = Path(root)
    v = json.loads((root / 'eval/verdict.json').read_text(encoding='utf-8'))
    g0 = (v.get('gates') or {}).get('G0_single_patch') or {}
    n = g0.get('n_in_slice')
    if n is None:
        m = json.loads((root / 'eval/metrics.json').read_text(encoding='utf-8'))
        n = m.get('main_n') or m.get('samples', {}).get('main_n')
    if not isinstance(n, int) or n <= 0:
        raise SystemExit('PAGE_CHECK_FAIL no main_n')
    return n

def check(root='.'):
    root = Path(root)
    n = main_n(root)
    forms = {str(n), f'{n:,}'}
    bad = []
    for name in PAGES:
        p = root / 'reports' / name
        if not p.exists():
            bad.append(f'{name}:missing')
            continue
        txt = p.read_text(encoding='utf-8')
        if not any(f in txt for f in forms):
            stale = sorted({m for m in re.findall(r'\b\d{4,6}\b', txt) if m.replace(',', '').isdigit()})
            bad.append(f'{name}:no_main_n({n});candidates={stale[:6]}')
    return n, bad

if __name__ == '__main__':
    n, bad = check()
    if bad:
        for b in bad:
            print('PAGE_STALE', b)
        print('PAGE_CHECK_FAIL', n)
        sys.exit(1)
    print(f'PAGE_CHECK PASS main_n={n} pages={len(PAGES)}')
