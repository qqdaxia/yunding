# -*- coding: utf-8 -*-
"""按预注册表跑 H1-H3（只读最新快照）。"""
import csv
import glob
import hashlib
import json
import math
import os
import random
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
E = os.path.join(ROOT, 'eval')
S = os.path.join(ROOT, 'store', 'snapshots')

# 估计量口径不可识别的假设：样本门即使过，也不得输出 gate_met=true
UNIT_INVALID = {'H2': 'D41', 'H3': 'D42'}

# MDE80 自检（只输出，不参与 verdict、不改任何判据阈值：5,600 / Δ=−0.10 / q / r 一律不动）
# 2.8016 = z(1−α/2)=1.959964（双侧 α=0.05）+ z(1−β)=0.841621（80% 功效）
MDE80_COEF = 2.8016
MDE80_MIN_EFFECT = 0.10
MDE80_FIELDS = ('coef', 'se_cr0', 'mde80', 'min_effect', 'status')
MDE80_BASIS = ('CR0 对局簇稳健 SE：Δ 的影响函数按 match_id 汇总，'
               'Var=G/(G−1)·Σ_g(Σ_i IF_i)²；双侧 α=0.05、80% 功效；仅自检，不改判级')


def cr0_se(pairs_a, pairs_b):
    """CR0 对局簇稳健标准误（等权两臂均值差的 Δ）。

    pairs_* = [(match_id, placement)]；影响函数 a 臂 +(y−ȳ_a)/n_a、b 臂 −(y−ȳ_b)/n_b，
    按 match_id 汇总后 Var=G/(G−1)·Σ_g S_g²，G 为该对涉及的局数。
    """
    na, nb = len(pairs_a), len(pairs_b)
    if na < 2 or nb < 2:
        raise SystemExit('MDE80_NO_DATA n_a=%d n_b=%d' % (na, nb))
    ma = sum(p for _, p in pairs_a) / na
    mb = sum(p for _, p in pairs_b) / nb
    sums = {}
    for m, p in pairs_a:
        sums[m] = sums.get(m, 0.0) + (p - ma) / na
    for m, p in pairs_b:
        sums[m] = sums.get(m, 0.0) - (p - mb) / nb
    g = len(sums)
    if g < 2:
        raise SystemExit('MDE80_CLUSTERS_TOO_FEW g=%d' % g)
    var = sum(s * s for s in sums.values()) * g / (g - 1.0)
    if not math.isfinite(var) or var <= 0:
        raise SystemExit('MDE80_VAR_INVALID var=%r' % var)
    return math.sqrt(var), g


def mde80_value(se):
    """MDE80 = 2.8016 × SE_CR0，并给出与 0.10 比较的 pass/fail。"""
    if isinstance(se, bool) or not isinstance(se, (int, float)):
        raise SystemExit('MDE80_SE_INVALID se=%r' % (se,))
    if not math.isfinite(se) or se <= 0:
        raise SystemExit('MDE80_SE_INVALID se=%r' % (se,))
    v = round(MDE80_COEF * se, 4)
    return v, ('pass' if v <= MDE80_MIN_EFFECT + 1e-9 else 'fail')


def mde80(pairs_a, pairs_b):
    se, g = cr0_se(pairs_a, pairs_b)
    v, status = mde80_value(se)
    return {'coef': MDE80_COEF, 'se_cr0': round(se, 6), 'mde80': v,
            'min_effect': MDE80_MIN_EFFECT, 'status': status,
            'status_rule': 'pass = MDE80 ≤ 0.10（对门槛级效应有 80% 功效）；fail = 功效不足',
            'g_clusters': g, 'n_a': len(pairs_a), 'n_b': len(pairs_b),
            'basis': MDE80_BASIS}


def require_mde80(rec, key):
    """fail-closed：MDE80 自检字段缺失或非法即报错，不允许静默跳过。"""
    m = rec.get('mde80') if isinstance(rec, dict) else None
    if not isinstance(m, dict):
        raise SystemExit('MDE80_MISSING %s: 缺 mde80 字段' % key)
    missing = [k for k in MDE80_FIELDS if k not in m]
    if missing:
        raise SystemExit('MDE80_MISSING %s: 缺字段 %s' % (key, ','.join(missing)))
    for k in ('coef', 'se_cr0', 'mde80', 'min_effect'):
        v = m[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise SystemExit('MDE80_INVALID %s.%s=%r' % (key, k, v))
    if m['se_cr0'] <= 0 or m['mde80'] <= 0:
        raise SystemExit('MDE80_INVALID %s: se_cr0/mde80 必须为正' % key)
    want = 'pass' if m['mde80'] <= m['min_effect'] + 1e-9 else 'fail'
    if m['status'] != want:
        raise SystemExit('MDE80_INCONSISTENT %s: status=%s 但 mde80=%s min_effect=%s'
                         % (key, m['status'], m['mde80'], m['min_effect']))
    return m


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
    arms = {}
    arms['H1'] = ([(r['match_id'], float(r['placement'])) for r in T if r['trait'] == 'DA_KDA19' and r['num_units'] == '6'],
                  [(r['match_id'], float(r['placement'])) for r in T if r['trait'] == 'DA_KDA19' and r['num_units'] == '4'])
    res['H1'] = delta(*arms['H1'])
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
    arms['H2'] = ([(m, y) for (m, _p), (y, a, _b) in h2.items() if a],
                  [(m, y) for (m, _p), (y, _a, b) in h2.items() if b])
    res['H2'] = delta(*arms['H2'])
    # H3 点估计也按玩家-局（每玩家每局一票），避免行数重复计权；口径仍判 unit_invalid
    best = {}
    place = {}
    for r in U:
        c = cost.get(norm(r['character_id']), 0)
        k = (r['match_id'], r['puuid'])
        if c > best.get(k, 0):
            best[k] = c
        place[k] = float(r['placement'])
    arms['H3'] = ([(m, place[(m, p)]) for (m, p), c in best.items() if c == 5],
                  [(m, place[(m, p)]) for (m, p), c in best.items() if c == 4])
    res['H3'] = delta(*arms['H3'])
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
        # MDE80 自检：只新增输出字段，verdict/阈值/CI 不动；字段缺失或非法即 fail-closed 报错
        v['mde80'] = mde80(*arms[k])
        require_mde80(v, k)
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
    meta['mde80'] = {'coef': MDE80_COEF, 'min_effect': MDE80_MIN_EFFECT, 'basis': MDE80_BASIS,
                     'note': 'MDE80=2.8016×SE_CR0 只作自检输出，不参与 verdict，不改阈值'
                             '（publish_min_matches=5600、Δ=−0.10、q=0.05、r 由 qbudget 管理）'}
    res['meta'] = meta
    for k, v in res.items():
        if k == 'meta':
            continue
        if v is None:
            print(k, 'NO_DATA'); continue
        print(k, 'unit', v.get('unit'), 'delta', v['delta'], 'ci', v['ci'], 'n', v['n_a'], v['n_b'],
              'matches', v['n_matches_a'], v['n_matches_b'], v['verdict'])
    print('MDE80 coef=%s min_effect=%s %s'
          % (MDE80_COEF, MDE80_MIN_EFFECT,
             ' '.join('%s=%s(%s)' % (k, v['mde80']['mde80'], v['mde80']['status'])
                      for k, v in res.items() if k != 'meta' and v)))
    json.dump(res, open(os.path.join(E, 'hypotheses.json'), 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
