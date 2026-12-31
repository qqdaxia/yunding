# -*- coding: utf-8 -*-
"""审计层：只读最新快照，复核口径、名次闭合、唯一键、覆盖度、重算与哈希。"""
import argparse
import csv
import glob
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def find_snapshot(root=ROOT, explicit=None):
    """解析快照目录；缺 store/snapshots/dt=* 时返回 None（由调用方 fail-closed）。"""
    if explicit:
        p = explicit if os.path.isabs(explicit) else os.path.join(root, explicit)
        return p if os.path.isdir(p) else None
    snaps = sorted(glob.glob(os.path.join(root, 'store', 'snapshots', 'dt=*')))
    return snaps[-1] if snaps else None


def load(name, snap):
    return list(csv.DictReader(open(os.path.join(snap, name), encoding='utf-8')))


def recompute(ids, U, T, I):
    acc = {k: defaultdict(lambda: [0, 0.0]) for k in ('units', 'traits')}
    islot = Counter()
    iunit = defaultdict(lambda: [0, 0.0])
    combos = defaultdict(lambda: [0, 0.0])
    for r in U:
        if r['match_id'] not in ids:
            continue
        pl = float(r['placement'])
        acc['units'][r['character_id']][0] += 1
        acc['units'][r['character_id']][1] += pl
        its = [x for x in (r.get('items') or '').split('|') if x]
        for it in its:
            islot[it] += 1
        # 同名装备每单位只计 1 次：n_units 与均值都按单位
        for it in set(its):
            iunit[it][0] += 1
            iunit[it][1] += pl
        if len(its) == 3:
            k = 'COMBO|' + '|'.join(sorted(its))
            combos[k][0] += 1
            combos[k][1] += pl
    for r in T:
        if r['match_id'] not in ids:
            continue
        k = '%s:%s' % (r['trait'], r['num_units'])
        acc['traits'][k][0] += 1
        acc['traits'][k][1] += float(r['placement'])
    slot_i = Counter()
    for r in I:
        if r['match_id'] in ids:
            slot_i[r['item']] += 1
    return acc, islot, iunit, combos, slot_i


def board_audit(ids, snap, expect_patch, root=ROOT):
    """board 层（对局 × 玩家）审计：分母、主键、名次闭合、与快照逐项对账、泄漏列。

    数据来自 store/v2/fact_board 的 parquet（= src/build_v2_board.py 的产物）；
    读 parquet 必须 hive_partitioning=false，否则目录名 patch_id=… 会生成虚拟列覆盖真值（M9）。
    """
    fails, facts = [], {}
    paths = sorted(glob.glob(os.path.join(root, 'store', 'v2', 'fact_board',
                                          'patch_id=*', 'part-*.parquet')))
    if not paths:
        return ['v2_board_missing'], facts
    import duckdb
    con = duckdb.connect()
    con.execute('CREATE TEMP TABLE sl(match_id VARCHAR)')
    con.executemany('INSERT INTO sl VALUES (?)', [(x,) for x in ids])
    con.execute('CREATE TEMP TABLE b AS SELECT * FROM read_parquet(?, hive_partitioning=false)', [paths])
    rows, matches = con.execute('SELECT count(*), count(DISTINCT match_id) FROM b').fetchone()
    pk_dup = con.execute('SELECT count(*) FROM (SELECT 1 FROM b '
                         'GROUP BY game, platform, match_id, puuid HAVING count(*) > 1)').fetchone()[0]
    miss = con.execute('SELECT count(*) FROM sl WHERE match_id NOT IN (SELECT match_id FROM b)').fetchone()[0]
    extra = con.execute('SELECT count(*) FROM (SELECT DISTINCT match_id FROM b '
                        'EXCEPT SELECT match_id FROM sl)').fetchone()[0]
    shape = con.execute('SELECT count(*) FROM (SELECT 1 FROM b GROUP BY match_id '
                        'HAVING count(*) <> 8 OR count(DISTINCT placement) <> 8)').fetchone()[0]
    top4_bad = con.execute('SELECT count(*) FROM b WHERE top4 <> (placement <= 4)').fetchone()[0]
    units, slots, traits, no_board = con.execute(
        'SELECT sum(units_n), sum(item_slot_n), sum(trait_rows + trait_unique_n), '
        'count(*) FILTER (WHERE units_n = 0) FROM b').fetchone()
    patches = sorted(r[0] for r in con.execute('SELECT DISTINCT patch_id FROM b').fetchall())
    cols = [r[0] for r in con.execute('DESCRIBE SELECT * FROM b').fetchall()]
    import leak_guard
    leak = [c for c in cols if leak_guard._norm_key(c) in leak_guard.LEAK_NORMALIZED]
    facts = {'rows': int(rows), 'matches': int(matches), 'pk_dup': int(pk_dup),
             'units': int(units), 'item_slots': int(slots), 'traits': int(traits),
             'no_board': int(no_board), 'patch': patches}
    if rows != 8 * len(ids):
        fails.append('board_rows %d != 8 x slice %d' % (rows, len(ids)))
    if pk_dup:
        fails.append('board_pk_dup %d' % pk_dup)
    if miss or extra:
        fails.append('board_slice_mismatch missing=%d extra=%d' % (miss, extra))
    if shape:
        fails.append('board_match_shape %d' % shape)
    if top4_bad:
        fails.append('board_top4_bad %d' % top4_bad)
    if patches != ['tft:%s' % expect_patch]:
        fails.append('board_patch %s != tft:%s' % (patches, expect_patch))
    if leak:
        fails.append('board_leak_field %s' % ','.join(leak))
    # 与快照对账（units/items/traits 行数与 board 聚合逐项相等，缺失即装载错误）
    for name, total in (('units.csv', units), ('items.csv', slots), ('traits.csv', traits)):
        p = os.path.join(snap, name)
        if not os.path.exists(p):
            fails.append('board_reconcile_missing_%s' % name)
            continue
        n = con.execute('SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) '
                        'JOIN sl USING (match_id)', [p]).fetchone()[0]
        if int(total) != int(n):
            fails.append('board_reconcile_%s %s != %s' % (name, total, n))
    con.close()
    return fails, facts


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT, help='隔离根（默认仓根）')
    ap.add_argument('--snapshot', default=None, help='快照目录（默认取 <root>/store/snapshots/dt=* 最新）')
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    E = os.path.join(root, 'eval')
    snap = find_snapshot(root, a.snapshot)
    if not snap:
        print('AUDIT_FAIL no_snapshot')
        return 2
    for req in ('metrics.json', 'verdict.json', 'slice.json'):
        if not os.path.exists(os.path.join(E, req)):
            print('AUDIT_FAIL missing_eval %s' % req)
            return 2
    fails = []
    try:
        m = json.load(open(os.path.join(E, 'metrics.json'), encoding='utf-8'))
        v = json.load(open(os.path.join(E, 'verdict.json'), encoding='utf-8'))
        s = json.load(open(os.path.join(E, 'slice.json'), encoding='utf-8'))
    except Exception as e:
        print('AUDIT_FAIL eval_unreadable %s' % e)
        return 2
    ids = set(s['match_ids'])
    g0 = m.get('gates', {}).get('G0_single_patch', {})
    if g0.get('n_in_slice') != len(ids):
        fails.append('g0_n %s != slice %d' % (g0.get('n_in_slice'), len(ids)))
    n2 = m.get('gates', {}).get('G2_sample', {}).get('n_matches', 0)
    if n2 < 5600 and v.get('verdict') != 'exploratory_only':
        fails.append('verdict_should_be_exploratory n=%s' % n2)
    if v.get('result_hash') != m.get('result_hash'):
        fails.append('verdict_hash_mismatch')
    rh = m.get('result_hash', '')
    if len(rh) != 64 or any(c not in '0123456789abcdef' for c in rh):
        fails.append('result_hash_bad')
    # fail-closed：切片哈希必须与 hypotheses.json 记录的来源哈希同源
    hp = os.path.join(E, 'hypotheses.json')
    if not os.path.exists(hp):
        fails.append('hypotheses_missing')
    else:
        hm = json.load(open(hp, encoding='utf-8')).get('meta') or {}
        sl_sha = hashlib.sha256(open(os.path.join(E, 'slice.json'), 'rb').read()).hexdigest()
        if not hm.get('slice_sha256'):
            fails.append('hypotheses_missing_slice_hash')
        elif hm['slice_sha256'] != sl_sha:
            fails.append('hypotheses_slice_hash_mismatch')
        if hm.get('slice_matches') != len(ids):
            fails.append('hypotheses_slice_matches_mismatch')
    try:
        matches = load('matches.csv', snap)
        P = load('participants.csv', snap)
        U = load('units.csv', snap)
        I = load('items.csv', snap)
        T = load('traits.csv', snap)
    except FileNotFoundError as e:
        print('AUDIT_FAIL missing_snapshot_file %s' % e)
        return 2
    src_bad = [r['match_id'] for r in matches if r['match_id'] in ids and r.get('source') != 'riot_match_v1']
    if src_bad:
        fails.append('external_in_main_slice %d' % len(src_bad))
    per = defaultdict(int)
    cnt = defaultdict(int)
    for r in P:
        if r['match_id'] in ids:
            per[r['match_id']] += int(r['placement'])
            cnt[r['match_id']] += 1
    bad = [k for k in per if per[k] != 36 or cnt[k] != 8]
    if bad:
        fails.append('placement_closure %d matches' % len(bad))
    # 恒 0 死字段必须已隔离出快照（不再当有效字段）
    if P and ('total_damage' in P[0] or 'players_eliminated' in P[0]):
        fails.append('dead_field_present')
    # 参赛者左连接覆盖：units_n=0 的人必须在场，且不能被 join 静默丢掉
    pu = {(r['match_id'], r['puuid']) for r in P if r['match_id'] in ids}
    uu = {(r['match_id'], r['puuid']) for r in U if r['match_id'] in ids}
    no_unit = sum(1 for r in P if r['match_id'] in ids and r['units_n'] == '0')
    if no_unit != len(pu - uu):
        fails.append('left_join_units_n0 %d != missing_unit_rows %d' % (no_unit, len(pu - uu)))
    if len(pu) != 8 * len(ids):
        fails.append('participants_not_8n %d vs %d' % (len(pu), 8 * len(ids)))
    # 唯一键：unit_seq / item_slot 必须把历史撞键全部唯一化
    uk = Counter((r['match_id'], r['puuid'], r['unit_seq']) for r in U if r['match_id'] in ids)
    uk_dup = sum(1 for x in uk.values() if x > 1)
    ik = Counter((r['match_id'], r['puuid'], r['unit_seq'], r['item_slot']) for r in I if r['match_id'] in ids)
    ik_dup = sum(1 for x in ik.values() if x > 1)
    if uk_dup:
        fails.append('unit_key_collision %d' % uk_dup)
    if ik_dup:
        fails.append('item_key_collision %d' % ik_dup)
    # items 空值口径：空串与 NULL 等价，item_n=0 的行数必须与空 items 行数一致
    empty_items = sum(1 for r in U if r['match_id'] in ids and (r.get('items') or '') == '')
    item_n0 = sum(1 for r in U if r['match_id'] in ids and r['item_n'] == '0')
    if empty_items != item_n0:
        fails.append('items_empty_mismatch %d vs item_n0 %d' % (empty_items, item_n0))
    if sum(int(r['item_n']) for r in U if r['match_id'] in ids) != sum(1 for r in I if r['match_id'] in ids):
        fails.append('item_rows_mismatch')
    # board 层（对局 × 玩家）：分母 = 切片局数 × 8；主键唯一；与快照逐项对账；泄漏列禁入
    board_fails, board = board_audit(ids, snap, (m.get('meta') or {}).get('patch'), root=root)
    fails.extend(board_fails)
    # time_eliminated：100% 覆盖且不超过 game_length+0.5s 容差（仅数据质量校验，非赛前特征）
    gl = {r['match_id']: float(r['game_length']) for r in matches}
    t_missing = t_bad = t_over = 0
    for r in P:
        if r['match_id'] not in ids:
            continue
        te = r.get('time_eliminated')
        if te in (None, ''):
            t_missing += 1
            continue
        try:
            x = float(te)
        except ValueError:
            t_bad += 1
            continue
        if x < 0 or x > gl[r['match_id']] + 0.5:
            t_over += 1
    if t_missing or t_bad or t_over:
        fails.append('time_eliminated missing=%d bad=%d over=%d' % (t_missing, t_bad, t_over))
    acc, islot, iunit, combos, slot_i = recompute(ids, U, T, I)
    bad_avg = []
    for cat in ('units', 'traits'):
        for rec in m[cat]:
            k = rec['key']
            n, tot = acc[cat].get(k, (0, 0.0))
            if n != rec['n']:
                bad_avg.append((cat, k, 'n', n, rec['n'])); continue
            if abs(tot / n - rec['avg']) > 6e-4:
                bad_avg.append((cat, k, 'avg', round(tot / n, 4), rec['avg']))
    for rec in m['items']:
        k = rec['key']
        n, tot = iunit.get(k, (0, 0.0))
        if rec['n_units'] != n:
            bad_avg.append(('items', k, 'n_units', n, rec['n_units'])); continue
        if rec['n_slots'] != islot.get(k, 0):
            bad_avg.append(('items', k, 'n_slots', islot.get(k, 0), rec['n_slots'])); continue
        if slot_i.get(k, 0) != rec['n_slots']:
            bad_avg.append(('items', k, 'items_csv_slots', slot_i.get(k, 0), rec['n_slots'])); continue
        if abs(tot / n - rec['avg']) > 6e-4:
            bad_avg.append(('items', k, 'avg', round(tot / n, 4), rec['avg']))
    for rec in m['combos']:
        k = rec['key']
        n, tot = combos.get(k, (0, 0.0))
        if rec['n_units'] != n:
            bad_avg.append(('combos', k, 'n_units', n, rec['n_units'])); continue
        if abs(tot / n - rec['avg']) > 6e-4:
            bad_avg.append(('combos', k, 'avg', round(tot / n, 4), rec['avg']))
    if bad_avg:
        fails.append('recompute_mismatch %d first=%s' % (len(bad_avg), bad_avg[:2]))
    maxn = max([x['n'] for x in (m['units'].values() if isinstance(m['units'], dict) else m['units'])] or [0])
    if maxn > 8 * len(ids):
        fails.append('unit_n_exceeds_rows %d' % maxn)
    it_slot_ge_unit = sum(1 for r in m['items'] if r['n_slots'] < r['n_units'])
    if it_slot_ge_unit:
        fails.append('item_slots_lt_units %d' % it_slot_ge_unit)
    print('AUDIT_PASS' if not fails else 'AUDIT_FAIL', 'slice', len(ids), 'placement_bad', len(bad),
          'unit_key_dup', uk_dup, 'item_key_dup', ik_dup, 'units_n0', no_unit,
          'time_eliminated missing', t_missing, 'over', t_over,
          'board', board.get('rows'), 'board_matches', board.get('matches'),
          'board_pk_dup', board.get('pk_dup'), 'board_units', board.get('units'),
          'board_item_slots', board.get('item_slots'), 'board_traits', board.get('traits'),
          'recomputed', sum(len(m[c]) for c in ('units', 'traits', 'items', 'combos')), 'records', '|', '; '.join(fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
