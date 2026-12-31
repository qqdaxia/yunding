# -*- coding: utf-8 -*-
"""解析层：raw -> store 快照（只读 raw，不覆盖 raw）。主键规范化，官方优先去重。"""
import collections
import csv
import datetime
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw')
CST = datetime.timezone(datetime.timedelta(hours=8))


def canon(mid):
    s = str(mid or '').strip()
    return s[3:] if s.startswith('KR_') else s


def rec_id(m):
    meta = m.get('metadata') or {}
    return canon(meta.get('match_id') or (m.get('info') or {}).get('matchId'))


def is_official(m):
    meta = m.get('metadata') or {}
    mid = str(meta.get('match_id') or '')
    src = str(meta.get('source') or '')
    return mid.startswith('KR_') and 'dakgg' not in src


def source_of(m):
    return 'riot_match_v1' if is_official(m) else 'dakgg_external'


def main():
    ms = json.load(open(os.path.join(RAW, 'matches.json')))
    chosen = {}
    stats = collections.Counter()
    for m in ms:
        mid = rec_id(m)
        if not mid:
            stats['no_id'] += 1
            continue
        prev = chosen.get(mid)
        if prev is None:
            chosen[mid] = m
            continue
        stats['dup'] += 1
        if is_official(m) and not is_official(prev):
            chosen[mid] = m
            stats['replaced_by_official'] += 1
    ms = list(chosen.values())
    print('dedupe removed', stats['dup'], 'kept', len(ms), 'replaced_by_official', stats['replaced_by_official'])
    raw_n = len(ms)
    drop = {'queue_not_1100': 0, 'set_not_19': 0, 'players_not_8': 0, 'bad_info': 0}
    keep = []
    for m in ms:
        i = m.get('info') or {}
        if not i.get('game_datetime'):
            drop['bad_info'] += 1
        elif i.get('queue_id') != 1100:
            drop['queue_not_1100'] += 1
        elif i.get('tft_set_number') != 19:
            drop['set_not_19'] += 1
        elif len(i.get('participants') or []) != 8:
            drop['players_not_8'] += 1
        else:
            keep.append(m)
    ms = keep
    if len(ms) != raw_n:
        print('store filter', raw_n, '->', len(ms), drop)
    if not ms:
        raise SystemExit('no valid matches after filter')
    dates = sorted({datetime.datetime.fromtimestamp(m['info']['game_datetime'] / 1000, CST).strftime('%Y-%m-%d') for m in ms})
    dt = dates[-1]
    out = os.path.join(ROOT, 'store', 'snapshots', 'dt=%s' % dt)
    os.makedirs(out, exist_ok=True)
    json.dump({'raw': raw_n, 'kept': len(ms), 'dropped': drop}, open(os.path.join(out, 'filter.json'), 'w'), ensure_ascii=False)
    M, P, U, T, I = [], [], [], [], []
    # 恒 0 死字段只做计数留档，不落快照：total_damage_to_players / players_eliminated
    dead = collections.Counter()
    t_missing = 0
    t_over = 0
    glen = {}
    for m in ms:
        i = m['info']
        mid = rec_id(m)
        glen[mid] = i['game_length']
        M.append({'match_id': mid, 'game_datetime': i['game_datetime'], 'game_version': i['game_version'],
                  'tft_set': i['tft_set_number'], 'queue_id': i['queue_id'], 'game_length': i['game_length'],
                  'source': source_of(m)})
        for p in i['participants']:
            # LK-01 / D52：last_round / time_eliminated 为淘汰瞬间（冠军为终局）的
            # post-hoc 终局字段，仅落盘作描述与数据质量校验，禁止进入赛前特征或预测用途。
            te = p.get('time_eliminated')
            if te is None:
                t_missing += 1
            elif te > glen[mid] + 0.5:
                t_over += 1
            if p.get('total_damage_to_players'):
                dead['total_damage_to_players_nz'] += 1
            if p.get('players_eliminated'):
                dead['players_eliminated_nz'] += 1
            P.append({'match_id': mid, 'puuid': p['puuid'], 'placement': p['placement'], 'level': p['level'],
                      'gold_left': p['gold_left'], 'last_round': p['last_round'],
                      'time_eliminated': '' if te is None else te,
                      'augments': '|'.join(p.get('augments') or []),
                      'units_n': len(p['units']), 'traits': '|'.join('%s:%s' % (t['name'], t['num_units']) for t in p['traits'])})
            for seq, u in enumerate(p['units']):
                its = u.get('itemNames') or []
                U.append({'match_id': mid, 'puuid': p['puuid'], 'unit_seq': seq, 'placement': p['placement'],
                          'character_id': u['character_id'], 'tier': u['tier'],
                          'item_n': len(its), 'items': '|'.join(its)})
                for slot, it in enumerate(its, 1):
                    I.append({'match_id': mid, 'puuid': p['puuid'], 'unit_seq': seq, 'item_slot': slot, 'item': it})
            for t in p['traits']:
                T.append({'match_id': mid, 'puuid': p['puuid'], 'placement': p['placement'],
                          'trait': t['name'], 'num_units': t['num_units'],
                          'style': t.get('style', t.get('tier_current', 0))})
    for name, rows in [('matches', M), ('participants', P), ('units', U), ('items', I), ('traits', T)]:
        with open(os.path.join(out, name + '.csv'), 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    pl = {k: sum(1 for r in P if r['placement'] == k) for k in range(1, 9)}
    n_m = len(M)
    # 重复键实测：unit_seq 唯一化后必须 0；item_slot 同理
    uk = collections.Counter((r['match_id'], r['puuid'], r['unit_seq']) for r in U)
    ik = collections.Counter((r['match_id'], r['puuid'], r['unit_seq'], r['item_slot']) for r in I)
    uk_dup = sum(1 for v in uk.values() if v > 1)
    ik_dup = sum(1 for v in ik.values() if v > 1)
    item_n_bad = sum(1 for r in U if r['item_n'] != len([x for x in r['items'].split('|') if x]))
    pu = {(r['match_id'], r['puuid']) for r in P}
    uu = {(r['match_id'], r['puuid']) for r in U}
    no_unit = sum(1 for r in P if r['units_n'] == 0)
    orphan = len(uu - pu)
    checks = {
        'C1_placement_balance': ('pass' if set(pl.values()) == {n_m} else 'fail', pl),
        'C2_single_set': ('pass' if len({m['tft_set'] for m in M}) == 1 else 'fail', sorted({m['tft_set'] for m in M})),
        'C3_single_queue': ('pass' if len({m['queue_id'] for m in M}) == 1 else 'fail', sorted({m['queue_id'] for m in M})),
        'C4_eight_per_match': ('pass' if all(v == 8 for v in collections.Counter(r['match_id'] for r in P).values()) else 'fail', n_m * 8),
        'C5_augments_present': ('warn' if not any(r['augments'] for r in P) else 'pass', sum(1 for r in P if r['augments'])),
        'C6_level_range': ('pass' if all(1 <= r['level'] <= 11 for r in P) else 'fail', [min(r['level'] for r in P), max(r['level'] for r in P)]),
        'C7_unit_key_unique': ('pass' if uk_dup == 0 else 'fail', {'dup_rows': uk_dup, 'key': 'match_id+puuid+unit_seq', 'units': len(U)}),
        'C8_item_key_unique': ('pass' if ik_dup == 0 else 'fail', {'dup_rows': ik_dup, 'key': 'match_id+puuid+unit_seq+item_slot', 'items': len(I)}),
        'C9_items_consistent': ('pass' if item_n_bad == 0 and len(I) == sum(r['item_n'] for r in U) else 'fail',
                                {'item_n_mismatch': item_n_bad, 'item_rows': len(I), 'item_slots_sum': sum(r['item_n'] for r in U),
                                 'empty_item_units': sum(1 for r in U if r['item_n'] == 0)}),
        'C10_time_eliminated': ('pass' if t_missing == 0 and t_over == 0 else 'fail',
                                {'missing': t_missing, 'over_game_length_0.5s': t_over, 'rows': len(P),
                                 'min': round(min(float(r['time_eliminated']) for r in P), 2),
                                 'max': round(max(float(r['time_eliminated']) for r in P), 2)}),
        'C11_left_join_coverage': ('pass' if orphan == 0 and len(P) == n_m * 8 else 'fail',
                                   {'participants': len(P), 'participants_without_units': no_unit,
                                    'participants_without_unit_rows': len(pu - uu), 'unit_orphans': orphan}),
        'C12_dead_fields_isolated': ('pass' if not dead else 'fail',
                                     {'raw_nonzero': dict(dead), 'columns_written': 0,
                                      'note': 'total_damage_to_players / players_eliminated 恒 0，未写入快照'}),
    }
    status = 'fail' if any(v[0] == 'fail' for v in checks.values()) else ('warn' if any(v[0] == 'warn' for v in checks.values()) else 'pass')
    src = collections.Counter(m['source'] for m in M)
    json.dump({'snapshot': 'dt=%s' % dt, 'matches': n_m, 'participants': len(P), 'units': len(U), 'items': len(I),
               'traits': len(T), 'sources': dict(src), 'checks': checks, 'status': status},
              open(os.path.join(out, 'validation.json'), 'w'), indent=1, ensure_ascii=False)
    print('snapshot', dt, 'matches', n_m, 'rows', len(P), len(U), len(I), len(T), 'sources', dict(src), 'status', status)
    return 0


if __name__ == '__main__':
    sys.exit(main())
