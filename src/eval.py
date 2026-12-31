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


MIN_OBSERVED_DAYS = 7
MIN_COLLECT_DAYS = 3
MIN_COVERAGE_RATIO = 0.70


def _coverage_start(patch, prov, start):
    """覆盖起点来源：announcement / first_match / unverified（C-11）。"""
    e = (prov or {}).get(patch)
    if not e:
        return 'unverified', None
    explicit = str(e.get('coverage_start_source') or '').strip().lower()
    if e.get('left_censored') or explicit == 'unverified':
        return 'unverified', None
    if explicit in ('announcement', 'first_match'):
        src = explicit
    elif all(str(e.get(f) or '').strip()
             for f in ('source_url', 'source_sha256', 'verified_by', 'verified_at')):
        src = 'announcement'
    elif str(e.get('first_match_ts') or '').strip():
        src = 'first_match'
    else:
        src = 'unverified'
    if src == 'unverified':
        return 'unverified', None
    if src == 'announcement':
        return ('announcement', start.isoformat()) if start else ('unverified', None)
    return 'first_match', e.get('first_match_ts')


def coverage_detail(patch_ts, cnt, valid_cal, prov, as_of_date, min_matches):
    """按 patch 计算覆盖证据与完整 patch 判定（C-10/C-11）。"""
    CST = datetime.timezone(datetime.timedelta(hours=8))
    cal_sorted = sorted(valid_cal)
    starts = {p: s for s, p in cal_sorted}
    next_start = {}
    for i, (s, p) in enumerate(cal_sorted):
        next_start[p] = cal_sorted[i + 1][0] if i + 1 < len(cal_sorted) else None
    detail = {}
    for p, n in cnt.items():
        if p is None:
            continue
        ts_list = patch_ts.get(p) or []
        dates = sorted({datetime.datetime.fromtimestamp(t / 1000, CST).date() for t in ts_list})
        observed_days = len(dates)
        collect_days = len(dates)
        start = starts.get(p)
        if start is None:
            alive_days = 0
            ratio = 0.0
        else:
            end_date = as_of_date
            ns = next_start.get(p)
            if ns is not None:
                end_date = min(end_date, ns.date() - datetime.timedelta(days=1))
            alive_days = max(1, (end_date - start.date()).days + 1)
            ratio = round(min(1.0, observed_days / float(alive_days)), 4)
        source, cov_start = _coverage_start(p, prov, start)
        reasons = []
        if n < min_matches:
            reasons.append('n_lt_min')
        if observed_days < MIN_OBSERVED_DAYS:
            reasons.append('observed_days_lt_7')
        if collect_days < MIN_COLLECT_DAYS:
            reasons.append('collect_days_lt_3')
        if ratio < MIN_COVERAGE_RATIO:
            reasons.append('coverage_ratio_lt_0.70')
        if source == 'unverified':
            reasons.append('coverage_start_unverified')
        detail[p] = {'matches': int(n), 'observed_days': observed_days,
                     'collect_days': collect_days, 'patch_alive_days': alive_days,
                     'coverage_ratio': ratio, 'coverage_start': cov_start,
                     'coverage_start_source': source,
                     'complete': not reasons, 'reasons': reasons}
    return detail


def coverage(patch_ts, cnt, valid_cal, prov, as_of_date, min_matches):
    """coverage_detail 的别名（契约 C-11 中的覆盖证据计算入口）。"""
    return coverage_detail(patch_ts, cnt, valid_cal, prov, as_of_date, min_matches)


def g5_patches(patch_counts, min_matches, need, detail=None, n_complete=None,
               lock_exploratory=False):
    """G5 跨 patch：只数完整 patch（局数+自然日+采集日+覆盖率，且起点可证）。

    detail 缺失时 fail-closed（不能把局数够当成完整 patch）；阈值与 need 语义不变。
    """
    if lock_exploratory:
        n = 0
    elif n_complete is not None:
        n = n_complete
    elif detail is None:
        n = 0
    else:
        n = sum(1 for p, v in detail.items()
                if v.get('complete') and v.get('matches', patch_counts.get(p, 0)) >= min_matches)
    return {'n_patches': n, 'need': need,
            'status': 'pass' if (n >= need and not lock_exploratory) else 'exploratory_only'}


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
    if os.path.exists(nxt):
        rel_next = os.path.relpath(nxt, ROOT)
        print('G7_NEXT_PENDING %s 待人工 accept（python3 src/g7_accept.py --from %s '
              '--by <代号> --note <一句话>）' % (rel_next, rel_next), flush=True)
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
    import patch_calendar_check

    cfg_entries = CFG.get('patch_calendar_ts')
    prov = {}
    if cfg_entries is not None:
        t0_detail, t0_failures = patch_calendar_check.check_detail(cfg=CFG)
        prov = {e.get('patch'): e for e in cfg_entries if e.get('patch')}
        valid_cal = []
        for e in cfg_entries:
            if t0_detail.get(e.get('patch')):
                continue
            try:
                valid_cal.append((datetime.datetime.fromisoformat(e['start_cst']), e['patch']))
            except Exception:
                continue
        valid_cal.sort()
        if t0_failures:
            print('T0_CHECK_FAIL', '; '.join(t0_failures), flush=True)
    else:
        t0_detail, t0_failures = {}, []
        valid_cal = sorted(_CAL)
    if not valid_cal:
        # 全部日历条目未通过 T0 校验：仍尽量按原始日历产出降级产物，不静默通过
        for e in (cfg_entries or []):
            try:
                valid_cal.append((datetime.datetime.fromisoformat(e['start_cst']), e['patch']))
            except Exception:
                continue
        valid_cal.sort()
    if not valid_cal:
        print('T0_CHECK_FAIL no_valid_calendar', flush=True)
        return 2

    m2p = {}
    patch_ts = collections.defaultdict(list)
    for m in M:
        ts = int(m['game_datetime'])
        p = _patch_of(ts, valid_cal)
        m2p[m['match_id']] = p
        patch_ts[p].append(ts)
    cnt = collections.Counter(m2p.values())
    latest = valid_cal[-1][1] if valid_cal else None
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
    snap_name = os.path.basename(snap)
    try:
        as_of_date = datetime.date.fromisoformat(snap_name.split('=', 1)[1][:10])
    except Exception:
        all_dates = [datetime.datetime.fromtimestamp(int(m['game_datetime']) / 1000,
                      datetime.timezone(datetime.timedelta(hours=8))).date() for m in M]
        as_of_date = max(all_dates) if all_dates else datetime.date.today()
    det_cover = coverage_detail(patch_ts, cnt, valid_cal, prov, as_of_date,
                                CFG['publish_min_matches'])
    main_cov = det_cover.get(main_patch) or {
        'coverage_start_source': 'unverified', 'coverage_start': None,
        'patch_alive_days': 0, 'observed_days': 0, 'collect_days': 0,
        'coverage_ratio': 0.0, 'complete': False, 'reasons': ['no_main_patch'],
        'matches': 0}
    unverified_main = main_cov.get('coverage_start_source') == 'unverified'
    n_complete = 0 if unverified_main else sum(1 for v in det_cover.values() if v.get('complete'))
    gates = {
        'G0_single_patch': {'patch': main_patch, 'n_in_slice': n_m, 'excluded_other_patch': sum(v for k, v in cnt.items() if k != main_patch),
                            'excluded_external': len(patch_ids) - n_m, 'attribution': 'inferred_by_game_datetime',
                            'status': 'fail' if t0_failures else 'pass'},
        'G2_sample': {'n_matches': n_m, 'need': CFG['publish_min_matches'],
                      'status': 'pass' if n_m >= CFG['publish_min_matches'] else 'exploratory_only'},
        'G5_patches': g5_patches(cnt, CFG['publish_min_matches'], CFG['publish_min_patches'],
                                 detail=det_cover, n_complete=n_complete,
                                 lock_exploratory=unverified_main),
        'G5_detail': {'status': 'info', 'patches': det_cover,
                      'note': '完整 patch = 局数≥publish_min_matches 且 自然日≥7 且 采集日≥3 且 coverage_ratio≥0.70；起点不可证锁 exploratory_only'},
        'G7_reproducible': {'status': 'pass'},
    }
    res = {'meta': {'game': CFG['game'], 'snapshot': os.path.basename(snap), 'matches': n_m,
                    'patch': main_patch, 'patch_counts': dict(cnt), 'source': 'riot_match_v1',
                    'excluded_external': len(patch_ids) - n_m, 'sensitivity_matches': len(mixed_ids),
                    'participants': len(P), 'participants_without_units': units_n_zero,
                    'items_basis': 'n_slots=装备栏槽位出现次数（同名装备各计一次）；n_units=携带该装备的单位数（同一单位同名装备只计一次）；combos 的 n_units=出现该三件套的单位数',
                    'patch_note': CFG['patch_calendar_note'],
                    't0_check': {'status': 'fail' if t0_failures else 'pass',
                                 'failures': list(t0_failures)},
                    'coverage_start_source': main_cov.get('coverage_start_source'),
                    'coverage_start': main_cov.get('coverage_start'),
                    'patch_alive_days': main_cov.get('patch_alive_days'),
                    'observed_days': main_cov.get('observed_days'),
                    'collect_days': main_cov.get('collect_days'),
                    'coverage_ratio': main_cov.get('coverage_ratio'),
                    'n_complete': n_complete,
                    'G5_detail': det_cover},
           'units': units, 'traits': traits, 'items': items, 'combos': combos, 'gates': gates}
    payload = json.dumps({k: res[k] for k in ('units', 'traits', 'items', 'combos')}, sort_keys=True, ensure_ascii=False)
    h = hashlib.sha256(payload.encode()).hexdigest()
    res['result_hash'] = h
    gates['G7_reproducible'] = g7_gate(h, slice_sha256)
    json.dump(res, open(os.path.join(ROOT, 'eval', 'metrics.json'), 'w'), indent=1, ensure_ascii=False)
    ver = 'fail' if any(v['status'] == 'fail' for v in gates.values()) else ('exploratory_only' if any(v['status'] == 'exploratory_only' for v in gates.values()) else 'pass')
    verdict_obj = {'result_hash': h, 'verdict': ver, 'gates': gates}
    if unverified_main:
        verdict_obj['downgrade_reason'] = 'coverage_start_unverified'
    elif t0_failures:
        verdict_obj['downgrade_reason'] = 't0_check_failed'
    json.dump(verdict_obj, open(os.path.join(ROOT, 'eval', 'verdict.json'), 'w'), indent=1)
    print('units', len(units), 'traits', len(traits), 'items', len(items), 'combos', len(combos),
          'n', n_m, 'external', len(patch_ids) - n_m, 'hash', h[:16], 'verdict', ver,
          'participants', len(P), 'units_n0', units_n_zero)
    return 0


if __name__ == '__main__':
    sys.exit(main())
