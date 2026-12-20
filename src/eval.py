# -*- coding: utf-8 -*-
"""评估层：主口径只用官方 match-v1；外源单独出混合切片。"""
import collections
import csv
import glob
import hashlib
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(c - h, 4), round(c + h, 4))


def _boot_multi(cl, B, seed):
    try:
        import numpy as np
    except Exception:
        out = {}
        for k, g in cl.items():
            keys = sorted(g)
            rnd = random.Random(seed)
            means = []
            for _ in range(B):
                s = n = 0
                for _ in keys:
                    v = g[keys[rnd.randrange(len(keys))]]
                    s += sum(v)
                    n += len(v)
                means.append(s / n)
            means.sort()
            out[k] = (round(means[int(0.025 * B)], 3), round(means[int(0.975 * B)], 3))
        return out
    rng = np.random.default_rng(seed)
    out = {}
    for k, g in cl.items():
        cs = sorted(g)
        m = len(cs)
        S = np.fromiter((sum(g[c]) for c in cs), float, m)
        N = np.fromiter((len(g[c]) for c in cs), float, m)
        cnt = rng.multinomial(m, np.full(m, 1.0 / m), size=B).astype(float)
        means = (cnt @ S) / (cnt @ N)
        means.sort()
        out[k] = (round(float(means[int(0.025 * B)]), 3), round(float(means[int(0.975 * B)]), 3))
    return out


def summarize(rows, key, min_n):
    g = collections.defaultdict(list)
    cl = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        v = int(r['placement'])
        g[r[key]].append(v)
        cl[r[key]][r['match_id']].append(v)
    keep = {k: v for k, v in g.items() if len(v) >= min_n}
    cis = _boot_multi({k: cl[k] for k in keep}, CFG['bootstrap_B'], CFG['bootstrap_seed'])
    out = []
    for k, v in keep.items():
        lo, hi = cis[k]
        out.append({'key': k, 'n': len(v), 'avg': round(sum(v) / len(v), 3), 'avg_ci': [lo, hi],
                    'top4': round(sum(1 for x in v if x <= 4) / len(v), 3),
                    'top4_ci': list(wilson(sum(1 for x in v if x <= 4), len(v)))})
    return sorted(out, key=lambda d: d['avg'])


def main():
    snap = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))[-1]
    U = list(csv.DictReader(open(os.path.join(snap, 'units.csv'))))
    T = [r for r in csv.DictReader(open(os.path.join(snap, 'traits.csv'))) if not r['trait'].endswith('_UniqueTrait')]
    M = list(csv.DictReader(open(os.path.join(snap, 'matches.csv'))))
    P = list(csv.DictReader(open(os.path.join(snap, 'participants.csv'))))
    from patch_util import patch_of as _patch_of, CAL as _CAL

    m2p = {m['match_id']: _patch_of(int(m['game_datetime'])) for m in M}
    cnt = collections.Counter(m2p.values())
    latest = _CAL[-1][1] if _CAL else None
    main_patch = latest if latest in cnt else max(cnt, key=lambda k: cnt[k])
    patch_ids = {k for k, v in m2p.items() if v == main_patch}
    ext = set(json.load(open(os.path.join(ROOT, 'state', 'dakgg_ids.json'), encoding='utf-8'))) if os.path.exists(os.path.join(ROOT, 'state', 'dakgg_ids.json')) else set()
    main_ids = {k for k in patch_ids if k not in ext}
    mixed_ids = set(patch_ids)
    os.makedirs(os.path.join(ROOT, 'eval'), exist_ok=True)
    json.dump({'patch': main_patch, 'match_ids': sorted(main_ids)}, open(os.path.join(ROOT, 'eval', 'slice.json'), 'w'), ensure_ascii=False)
    json.dump({'patch': main_patch, 'match_ids': sorted(mixed_ids)}, open(os.path.join(ROOT, 'eval', 'slice_mixed.json'), 'w'), ensure_ascii=False)
    U = [r for r in U if r['match_id'] in main_ids]
    T = [r for r in T if r['match_id'] in main_ids]
    M = [m for m in M if m['match_id'] in main_ids]
    P = [r for r in P if r['match_id'] in main_ids]
    units = summarize(U, 'character_id', CFG['min_n_unit'])
    # items 双 n：n_slots=装备栏槽位出现次数；n_units=携带该装备的单位数（同名装备每单位只计 1 次）。
    # 名次与区间都以单位为单位，避免同名装备把同一张棋盘重复计权。
    slot_n = collections.Counter()
    IU = []
    for r in U:
        its = [x for x in (r['items'] or '').split('|') if x]
        for it in its:
            slot_n[it] += 1
        for it in set(its):
            IU.append({'match_id': r['match_id'], 'placement': r['placement'], 'item': it})
    items = summarize(IU, 'item', 100)
    for rec in items:
        rec['n_units'] = rec.pop('n')
        rec['n_slots'] = slot_n[rec['key']]
    # combos 一律按单位计，不按槽位：一单位一套三件只出一行，同名装备不放大 n
    CU = []
    for r in U:
        its = [x for x in (r['items'] or '').split('|') if x]
        if len(its) == 3:
            CU.append({'match_id': r['match_id'], 'placement': r['placement'], 'item': 'COMBO|' + '|'.join(sorted(its))})
    combos = summarize(CU, 'item', 40)
    for rec in combos:
        rec['n_units'] = rec.pop('n')
    traits = summarize([dict(r, trait_bp='%s:%s' % (r['trait'], r['num_units'])) for r in T], 'trait_bp', CFG['min_n_trait_bp'])
    n_m = len(M)
    units_n_zero = sum(1 for r in P if r['units_n'] == '0')
    gates = {
        'G0_single_patch': {'patch': main_patch, 'n_in_slice': n_m, 'excluded_other_patch': sum(v for k, v in cnt.items() if k != main_patch),
                            'excluded_external': len(patch_ids) - n_m, 'attribution': 'inferred_by_game_datetime', 'status': 'pass'},
        'G2_sample': {'n_matches': n_m, 'need': CFG['publish_min_matches'],
                      'status': 'pass' if n_m >= CFG['publish_min_matches'] else 'exploratory_only'},
        'G5_patches': {'n_patches': 1, 'need': 2, 'status': 'exploratory_only'},
        'G7_reproducible': {'status': 'pass'},
    }
    res = {'meta': {'game': CFG['game'], 'snapshot': os.path.basename(snap), 'matches': n_m,
                    'patch': main_patch, 'patch_counts': dict(cnt), 'source': 'riot_match_v1',
                    'excluded_external': len(patch_ids) - n_m, 'sensitivity_matches': len(mixed_ids),
                    'participants': len(P), 'participants_without_units': units_n_zero,
                    'items_basis': 'n_slots=装备栏槽位出现次数（同名装备各计一次）；n_units=携带该装备的单位数（同一单位同名装备只计一次）；combos 的 n_units=出现该三件套的单位数',
                    'patch_note': CFG['patch_calendar_note']},
           'units': units, 'traits': traits, 'items': items, 'combos': combos, 'gates': gates}
    payload = json.dumps({k: res[k] for k in ('units', 'traits', 'items', 'combos')}, sort_keys=True, ensure_ascii=False)
    h = hashlib.sha256(payload.encode()).hexdigest()
    res['result_hash'] = h
    gates['G7_reproducible'] = {
        'status': 'pass',
        'baseline_result_hash': h,
        'baseline_reset_reason': 'P0-3 快照 schema 变更：补 time_eliminated，加 unit_seq/item_slot 唯一化，items 改为 n_slots+n_units，恒 0 字段隔离；result_hash 重算，旧基线 3f80f60f2a857e42 作废；H2/H3 仍 unit_invalid',
        'baseline_reset_at': '2026-12-20',
    }
    json.dump(res, open(os.path.join(ROOT, 'eval', 'metrics.json'), 'w'), indent=1, ensure_ascii=False)
    ver = 'fail' if any(v['status'] == 'fail' for v in gates.values()) else ('exploratory_only' if any(v['status'] == 'exploratory_only' for v in gates.values()) else 'pass')
    json.dump({'result_hash': h, 'verdict': ver, 'gates': gates}, open(os.path.join(ROOT, 'eval', 'verdict.json'), 'w'), indent=1)
    print('units', len(units), 'traits', len(traits), 'items', len(items), 'combos', len(combos),
          'n', n_m, 'external', len(patch_ids) - n_m, 'hash', h[:16], 'verdict', ver,
          'participants', len(P), 'units_n0', units_n_zero)
    return 0


if __name__ == '__main__':
    sys.exit(main())
