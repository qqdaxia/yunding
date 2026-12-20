# -*- coding: utf-8 -*-
"""按预注册表跑 H1-H3（只读最新快照）。"""
import csv
import glob
import hashlib
import json
import os
import random
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
E = os.path.join(ROOT, 'eval')
S = os.path.join(ROOT, 'store', 'snapshots')

# 估计量口径不可识别的假设：样本门即使过，也不得输出 gate_met=true
UNIT_INVALID = {'H2': 'D41', 'H3': 'D42'}


def norm(k):
    return re.sub(r'[^a-z]', '', str(k).lower().replace('da_', ''))


def load(p):
    return list(csv.DictReader(open(p, encoding='utf-8'))) if os.path.exists(p) else []


def boot_delta(rows_a, rows_b, B=2000, seed=20261216):
    ma, mb = {}, {}
    for m, p in rows_a:
        ma.setdefault(m, []).append(p)
    for m, p in rows_b:
        mb.setdefault(m, []).append(p)
    keys = sorted(set(ma) | set(mb))
    rnd = random.Random(seed)
    out = []
    for _ in range(B):
        sa = sb = na = nb = 0
        for k in [rnd.choice(keys) for _ in keys]:
            for p in ma.get(k, ()):
                sa += p; na += 1
            for p in mb.get(k, ()):
                sb += p; nb += 1
        if na and nb:
            out.append(sa / na - sb / nb)
    out.sort()
    return round(out[int(0.025 * len(out))], 4), round(out[int(0.975 * len(out)) - 1], 4)


def delta(a, b):
    if not a or not b:
        return None
    ma = sum(p for _, p in a) / len(a)
    mb = sum(p for _, p in b) / len(b)
    lo, hi = boot_delta(a, b)
    return {'n_a': len(a), 'n_b': len(b), 'n_matches_a': len({m for m, _ in a}), 'n_matches_b': len({m for m, _ in b}),
            'delta': round(ma - mb, 4), 'ci': [lo, hi], 'avg_a': round(ma, 4), 'avg_b': round(mb, 4)}


def load_cost():
    dd = json.load(open(os.path.join(ROOT, 'store', 'wiki', 'ddragon_tft.json'), encoding='utf-8'))
    return {k: (v.get('cost') or 0) for k, v in dd['units'].items()}


def compute(ids, U, T, cost):
    U = [r for r in U if r['match_id'] in ids]
    T = [r for r in T if r['match_id'] in ids]
    res = {}
    res['H1'] = delta([(r['match_id'], float(r['placement'])) for r in T if r['trait'] == 'DA_KDA19' and r['num_units'] == '6'],
                      [(r['match_id'], float(r['placement'])) for r in T if r['trait'] == 'DA_KDA19' and r['num_units'] == '4'])
    # H2 点估计按玩家-局（每个玩家每局一票），CI 仍按对局聚类
    h2 = {}
    for r in U:
        k = (r['match_id'], r['puuid'])
        n_it = len([x for x in (r['items'] or '').split('|') if x])
        c = h2.get(k)
        if c is None:
            h2[k] = [float(r['placement']), n_it >= 3, n_it == 2]
        else:
            if n_it >= 3:
                c[1] = True
            if n_it == 2:
                c[2] = True
    res['H2'] = delta([(m, y) for (m, _p), (y, a, _b) in h2.items() if a],
                      [(m, y) for (m, _p), (y, _a, b) in h2.items() if b])
    # H3 点估计也按玩家-局（每玩家每局一票），避免行数重复计权；口径仍判 unit_invalid
    best = {}
    place = {}
    for r in U:
        c = cost.get(norm(r['character_id']), 0)
        k = (r['match_id'], r['puuid'])
        if c > best.get(k, 0):
            best[k] = c
        place[k] = float(r['placement'])
    res['H3'] = delta([(m, place[(m, p)]) for (m, p), c in best.items() if c == 5],
                      [(m, place[(m, p)]) for (m, p), c in best.items() if c == 4])
    reg = {r['id']: r for r in csv.DictReader(open(os.path.join(ROOT, 'experiments', 'registry.csv'), encoding='utf-8'))}
    for k, v in res.items():
        if v is None:
            continue
        thr = float(reg[k]['threshold']); mn = int(reg[k]['min_n'])
        gate = min(v['n_matches_a'], v['n_matches_b']) >= mn
        v['gate_met'] = gate
        if k in UNIT_INVALID and gate:
            # H2/H3 估计量口径不可识别（见 state/h2_audit.md、state/h3_audit.md），不得输出 pass；
            # gate_met 与 verdict=unit_invalid 保持一致置 false，样本门结果只留在 published_record
            v['gate_met_published_record'] = gate
            v['gate_met'] = False
            v['gate_met_note'] = ('发布时按棋子行聚合记为 true；按 %s 撤为 unit_invalid，gate_met 置 false；'
                                  '点估计与 CI 未改' % UNIT_INVALID[k])
        v['unit'] = reg[k].get('unit') or ('unit-row' if k == 'H3' else 'player-match')
        if not gate:
            v['verdict'] = 'exploratory_only'
        elif k in UNIT_INVALID:
            v['verdict'] = 'unit_invalid'
        else:
            v['verdict'] = 'pass' if (v['delta'] <= thr and v['ci'][1] < 0) else 'fail'
    return res


def load_snapshot():
    snap = sorted(glob.glob(os.path.join(S, 'dt=*')))[-1]
    return load(os.path.join(snap, 'units.csv')), load(os.path.join(snap, 'traits.csv'))


def main():
    slice_path = os.path.join(E, 'slice.json')
    slice_bytes = open(slice_path, 'rb').read()
    ids = set(json.loads(slice_bytes.decode('utf-8'))['match_ids'])
    snap = os.path.basename(sorted(glob.glob(os.path.join(S, 'dt=*')))[-1])
    U, T = load_snapshot()
    res = compute(ids, U, T, load_cost())
    meta = {'slice_sha256': hashlib.sha256(slice_bytes).hexdigest(),
            'slice_matches': len(ids), 'snapshot': snap}
    mp = os.path.join(E, 'metrics.json')
    if os.path.exists(mp):
        meta['result_hash'] = json.load(open(mp, encoding='utf-8')).get('result_hash')
    res['meta'] = meta
    for k, v in res.items():
        if k == 'meta':
            continue
        if v is None:
            print(k, 'NO_DATA'); continue
        print(k, 'unit', v.get('unit'), 'delta', v['delta'], 'ci', v['ci'], 'n', v['n_a'], v['n_b'],
              'matches', v['n_matches_a'], v['n_matches_b'], v['verdict'])
    json.dump(res, open(os.path.join(E, 'hypotheses.json'), 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
