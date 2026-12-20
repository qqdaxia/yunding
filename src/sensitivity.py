# -*- coding: utf-8 -*-
"""敏感度：把外源场次并入后重算 H1-H3，与主口径并列。"""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import hypotheses as H  # noqa: E402


def main():
    E = os.path.join(ROOT, 'eval')
    main_ids = set(json.load(open(os.path.join(E, 'slice.json'), encoding='utf-8'))['match_ids'])
    mixed_ids = set(json.load(open(os.path.join(E, 'slice_mixed.json'), encoding='utf-8'))['match_ids'])
    ext_n = len(mixed_ids - main_ids)
    if ext_n == 0:
        json.dump({'skipped': True, 'reason': 'no_external_matches'}, open(os.path.join(E, 'sensitivity.json'), 'w'), ensure_ascii=False, indent=1)
        print('SENSITIVITY skipped: no external matches')
        return 0
    U, T = H.load_snapshot()
    cost = H.load_cost()
    main = H.compute(main_ids, U, T, cost)
    mixed = H.compute(mixed_ids, U, T, cost)
    out = {'external_matches': ext_n, 'main_n': len(main_ids), 'mixed_n': len(mixed_ids), 'items': {}}
    for k in ('H1', 'H2', 'H3'):
        m, x = main.get(k), mixed.get(k)
        out['items'][k] = {'main': m, 'mixed': x, 'delta_shift': (round(x['delta'] - m['delta'], 4) if m and x else None)}
        print(k, 'main', m and (m['delta'], m['ci']), 'mixed', x and (x['delta'], x['ci']))
    json.dump(out, open(os.path.join(E, 'sensitivity.json'), 'w'), ensure_ascii=False, indent=1)
    print('SENSITIVITY external', ext_n)
    return 0


if __name__ == '__main__':
    sys.exit(main())
