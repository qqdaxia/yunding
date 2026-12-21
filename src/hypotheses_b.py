# -*- coding: utf-8 -*-
"""H2b / H3b runner（预注册于 2026-12-20，只在下一完整 patch 判定）。

默认拒绝在 19.2 上出结论：必须显式 --patch 19.3+ 且 --allow-patch。
本模块只读快照；不写 eval/、reports/。
"""
import argparse, csv, json, os, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hypotheses import boot_delta, load_cost, norm  # noqa: E402

INACTIVE = 'H_B_NOT_ACTIVE'


def board_rows(units, participants):
    """按 (match_id, puuid) 聚合棋盘：费用列表、等级、名次。"""
    lv = {(r['match_id'], r['puuid']): int(float(r['level'])) for r in participants if r.get('level')}
    boards = {}
    for r in units:
        k = (r['match_id'], r['puuid'])
        b = boards.get(k)
        if b is None:
            b = boards[k] = {'costs': [], 'placement': float(r['placement']), 'level': lv.get(k)}
        c = cost_of(r)
        if c:
            b['costs'].append(c)
    return boards


_COST = None


def cost_of(r):
    global _COST
    if _COST is None:
        _COST = load_cost()
    return _COST.get(norm(r['character_id']), 0)


def classify(b):
    """返回 A/B/None 与排除原因（H3b 暴露定义写死）。"""
    cs = b['costs']
    if not cs:
        return None, 'no_cost'
    m, n5 = max(cs), sum(1 for c in cs if c == 5)
    if m == 5 and n5 >= 2:
        return 'A', None
    if m == 4 and n5 == 0:
        return 'B', None
    if m == 7:
        return None, 'max_cost_7'
    if n5 == 1:
        return None, 'n5_eq_1'
    if m == 5:
        return None, 'max5_n5_1'
    return None, 'other'


def pairs(boards):
    A, B, excl = {}, {}, defaultdict(int)
    for k, b in boards.items():
        arm, why = classify(b)
        if arm == 'A':
            A[k] = b
        elif arm == 'B':
            B[k] = b
        else:
            excl[why] += 1
    return A, B, dict(excl)


def delta_pm(A, B, B_boot=2000):
    rows_a = [(k[0], b['placement']) for k, b in A.items()]
    rows_b = [(k[0], b['placement']) for k, b in B.items()]
    ma = sum(p for _, p in rows_a) / len(rows_a)
    mb = sum(p for _, p in rows_b) / len(rows_b)
    lo, hi = boot_delta(rows_a, rows_b, B=B_boot)
    return {'n_a': len(rows_a), 'n_b': len(rows_b),
            'n_matches_a': len({m for m, _ in rows_a}), 'n_matches_b': len({m for m, _ in rows_b}),
            'delta': round(ma - mb, 4), 'ci': [lo, hi],
            'avg_a': round(ma, 4), 'avg_b': round(mb, 4)}


def mh_paired(A, B):
    """同局配对 MH 佐证：每局内两臂均值差按 nA*nB/(nA+nB) 加权。"""
    by = defaultdict(lambda: {'a': [], 'b': []})
    for (m, _p), b in A.items():
        by[m]['a'].append(b['placement'])
    for (m, _p), b in B.items():
        by[m]['b'].append(b['placement'])
    num = den = 0.0
    for m, d in by.items():
        if d['a'] and d['b']:
            w = len(d['a']) * len(d['b']) / (len(d['a']) + len(d['b']))
            num += w * (sum(d['a']) / len(d['a']) - sum(d['b']) / len(d['b']))
            den += w
    return round(num / den, 4) if den else None


def strata(A, B, cuts=((4, 7), (8, 8), (9, 9), (10, 99))):
    out = {}
    for lo, hi in cuts:
        a = {k: b for k, b in A.items() if b['level'] and lo <= b['level'] <= hi}
        bb = {k: b for k, b in B.items() if b['level'] and lo <= b['level'] <= hi}
        if len(a) < 30 or len(bb) < 30:
            out[f'{lo}-{hi}'] = {'n_a': len(a), 'n_b': len(bb), 'delta': None, 'note': 'thin'}
            continue
        out[f'{lo}-{hi}'] = delta_pm(a, bb, B_boot=400)
    return out


def verdict(res, strata_res, paired, threshold=-0.15, min_n=5600, control_min=1680, d8_9_share=None):
    if not res or res['n_matches_a'] < min_n or res['n_b'] < control_min:
        return 'inconclusive'
    if not (res['delta'] <= threshold and res['ci'][1] < 0):
        return 'inconclusive'
    if paired is None or paired >= 0:
        return 'inconclusive'
    for key in ('8-8', '9-9'):
        s = strata_res.get(key) or {}
        if s.get('delta') is not None and s['delta'] > 0:
            return 'rejected'
    if d8_9_share is not None and d8_9_share < 0.25:
        return 'inconclusive'
    return 'pass'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--patch', default='19.2')
    ap.add_argument('--allow-patch', action='store_true')
    ap.add_argument('--snapshot', default='store/snapshots/dt=2026-12-20')
    a = ap.parse_args(argv)
    if not a.allow_patch or tuple(int(x) for x in a.patch.split('.')[:2]) < (19, 3):
        print(f'{INACTIVE} patch={a.patch} 预注册仅在 19.3+ 判定；19.2 上不得宣称 H2b/H3b 通过')
        return 0
    u = list(csv.DictReader(open(os.path.join(a.snapshot, 'units.csv'), encoding='utf-8')))
    p = list(csv.DictReader(open(os.path.join(a.snapshot, 'participants.csv'), encoding='utf-8')))
    boards = board_rows(u, p)
    A, B, excl = pairs(boards)
    res = delta_pm(A, B)
    st = strata(A, B)
    res['strata'] = st
    res['mh_paired'] = mh_paired(A, B)
    res['excluded'] = excl
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
