# -*- coding: utf-8 -*-
"""评估层：主口径只用官方 match-v1；外源单独出混合切片。"""
import collections
import csv
import datetime
import glob
import hashlib
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
G7_BASELINE = os.path.join(ROOT, 'state', 'g7_baseline.json')
G7_NEXT = os.path.join(ROOT, 'state', 'g7_baseline.next.json')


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


def g5_patches(patch_counts, min_matches, need):
    """G5 跨 patch：完整 patch = 单 patch 局数达到发布样本门；按维表/配置阈值计数。"""
    n = sum(1 for v in patch_counts.values() if v >= min_matches)
    return {'n_patches': n, 'need': need,
            'status': 'pass' if n >= need else 'exploratory_only'}


def _read_baseline(p, rel):
    """读持久基线；缺失/不可读/字段不全/reason 空/deviations 非法时返回失败 dict。"""
    if not os.path.exists(p):
        return None, {'status': 'fail', 'reason': 'baseline_missing', 'baseline_path': rel,
                      'note': '缺少持久基线；需人工新建 %s（slice_sha256/result_hash/recorded_at/reason/deviations）' % rel}
    try:
        b = json.load(open(p, encoding='utf-8'))
    except Exception as e:
        return None, {'status': 'fail', 'reason': 'baseline_unreadable: %s' % e, 'baseline_path': rel}
    need = ('slice_sha256', 'result_hash', 'recorded_at', 'reason', 'deviations')
    missing = [k for k in need if k not in b]
    if missing:
        return None, {'status': 'fail', 'reason': 'baseline_incomplete missing=%s' % ','.join(missing),
                      'baseline_path': rel}
    if not str(b.get('reason') or '').strip():
        return None, {'status': 'fail', 'reason': 'baseline_reason_empty', 'baseline_path': rel}
    if not isinstance(b.get('deviations'), list):
        return None, {'status': 'fail', 'reason': 'baseline_deviations_invalid', 'baseline_path': rel}
    return b, None


def g7_gate(result_hash, slice_sha256, baseline_path=None, next_path=None):
    """G7：切片感知的持久基线比对。eval 只读正式基线，绝不写正式基线。

    - 同 slice + 同 result_hash：真复现 → pass；
    - 同 slice + 异 result_hash：同一数据版本算不出同一结果 → fail（非确定性）；
    - 异 slice：数据版本发生变化，可解释 → pass 并输出 G7_SLICE_CHANGED，
      同时写出 state/g7_baseline.next.json 待人工 accept 覆盖正式基线。
    """
    p = baseline_path or G7_BASELINE
    nxt = next_path or G7_NEXT
    rel = os.path.relpath(p, ROOT)
    b, err = _read_baseline(p, rel)
    if err:
        err.update({'current_result_hash': result_hash, 'current_slice_sha256': slice_sha256})
        return err
    same_slice = slice_sha256 == b['slice_sha256']
    same_hash = result_hash == b['result_hash']
    out = {'mode': 'slice_aware_baseline',
           'baseline_path': rel,
           'baseline_slice_sha256': b['slice_sha256'],
           'current_slice_sha256': slice_sha256,
           'baseline_result_hash': b['result_hash'],
           'current_result_hash': result_hash,
           'baseline_recorded_at': b['recorded_at'],
           'baseline_reason': b['reason'],
           'baseline_deviations': b['deviations']}
    if same_slice and same_hash:
        out['status'] = 'pass'
        return out
    if same_slice:
        out['status'] = 'fail'
        out['reason'] = 'result_hash_mismatch'
        out['note'] = ('同一 slice 下 result_hash 不同，属非确定性回归；需先查计算可复现性，'
                       '不得靠更新基线掩盖。')
        return out
    # slice 变化：数据增量，允许 pass，但必须在提交时人工 accept 新基线
    out['status'] = 'pass'
    out['warning'] = 'G7_SLICE_CHANGED'
    out['next_baseline_path'] = os.path.relpath(nxt, ROOT)
    out['note'] = ('slice_sha256 已变化（数据版本增量）。跨数据版本只要求切片变化可解释；'
                   '新基线已写入 %s，需在提交时人工核对并覆盖正式基线 %s。'
                   % (out['next_baseline_path'], rel))
    try:
        os.makedirs(os.path.dirname(nxt), exist_ok=True)
        with open(nxt, 'w', encoding='utf-8') as f:
            json.dump({
                'slice_sha256': slice_sha256,
                'result_hash': result_hash,
                'recorded_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                'reason': '待人工 accept：slice_sha256 与正式基线不同（数据增量），result_hash 随切片变化',
                'deviations': ['D50'],
            }, f, indent=1, ensure_ascii=False)
        print('G7_SLICE_CHANGED baseline_slice=%s current_slice=%s -> %s'
              % (b['slice_sha256'][:16], slice_sha256[:16], out['next_baseline_path']), flush=True)
    except Exception as e:
        out['status'] = 'fail'
        out['reason'] = 'next_baseline_write_failed: %s' % e
        print('G7_SLICE_CHANGED_WRITE_FAIL', e, flush=True)
    return out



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
    slice_sha256 = hashlib.sha256(open(os.path.join(ROOT, 'eval', 'slice.json'), 'rb').read()).hexdigest()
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
        # 排序后再落行：set 的迭代顺序随 PYTHONHASHSEED 变化，会让自助法把随机数
        # 分给不同装备，同一份数据算出不同 result_hash（G7 无法比对）。
        for it in sorted(set(its)):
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
        'G5_patches': g5_patches(cnt, CFG['publish_min_matches'], CFG['publish_min_patches']),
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
    gates['G7_reproducible'] = g7_gate(h, slice_sha256)
    json.dump(res, open(os.path.join(ROOT, 'eval', 'metrics.json'), 'w'), indent=1, ensure_ascii=False)
    ver = 'fail' if any(v['status'] == 'fail' for v in gates.values()) else ('exploratory_only' if any(v['status'] == 'exploratory_only' for v in gates.values()) else 'pass')
    json.dump({'result_hash': h, 'verdict': ver, 'gates': gates}, open(os.path.join(ROOT, 'eval', 'verdict.json'), 'w'), indent=1)
    print('units', len(units), 'traits', len(traits), 'items', len(items), 'combos', len(combos),
          'n', n_m, 'external', len(patch_ids) - n_m, 'hash', h[:16], 'verdict', ver,
          'participants', len(P), 'units_n0', units_n_zero)
    return 0


if __name__ == '__main__':
    sys.exit(main())
