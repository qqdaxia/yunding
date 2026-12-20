#!/usr/bin/env python3
"""dataj.cc 金铲铲聚合快照只读校验：分布自洽、站点字段复算、座位口径与对局数区间。

口径（2026-12-20 核实，见 state/dataj_version_check.md）：
- sampleCount = 人次（一条=某玩家某局落在该阵容，含一个名次），不是对局数；
  依据：33 套合计 63,803 = 0.9274×站点 gamesAnalyzed(68,799)，棋子层合计 577,499 = 8.395×局数。
- 对局数只能给区间：games_lower_bound = ceil(sample_count/8)，games_upper_bound = sample_count。
- 不输出 CI：座位级样本不是独立对局观测，任何区间都无效。
- 版本只认「时间窗内」，标签 19.2 与官方 19.19.3 的对应未证。

非官方源，不并入主口径；只输出 ext 表与 state 校验结果。
"""
import csv
import json
import math
import os
import sys
import hashlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'raw', 'dataj', '2026-12-20T0701_jjc_19.2.csv')
OUT = os.path.join(ROOT, 'state', 'dataj_jjc_19_2.json')
EXT = os.path.join(ROOT, 'store', 'ext', 'dataj_jjc_comp.csv')

SEATS_PER_GAME = 8
TEAM_N_GAMES = 5600

VERSION_CONCLUSION = {
    'verdict': '时间窗内、非官方、弱佐证',
    'label_mapping': 'unverified',
    'support': '站点 19.2 段 startTime=2026-12-17T01:00:00Z（12-17 09:00 CST）起，官方 19.19.3 version_start_time=2026-12-16 且 is_newest_version=1，19.19.2 已被取代 → 该段整个窗口落在 19.19.3 生效期内。',
    'against': '站点 4 段（19.1 / 19.1 (12/08) / 19.1a / 19.2）vs 官方 3 版；19.1 (12/08) 起于 12-08 09:00，早于官方 19.19.2 的 12-09 一天 → 段界不是补丁界，标签不可直接映射。',
    'unproven': ['段首 6h（12-17 09:00–14:57 CST）是否已换版',
                 '「19.2」与「19.19.3」的命名对应',
                 '站点无口径说明页'],
    'evidence_file': 'state/dataj_version_check.md',
}

CI_NOTE = '原 avg_ci95/ci_low/ci_high 以 sampleCount 当独立观测数计算，样本单位是座位不是对局，区间无效；已删除，不得还原为可用区间。'
COUNT_BASIS = ('sampleCount 为人次（一条=某玩家某局落在该阵容，含一个名次）；'
               '站点 /api/web/stats/summary 另给 gamesAnalyzed=68,799（局数总量，不按阵容拆分）'
               '与 playersAnalyzed=8,603；33 套 sampleCount 合计 63,803 = 0.9274×局数，'
               '棋子层合计 577,499 = 8.395×局数，故 sampleCount 不是局数。')


def main():
    raw = open(SRC, 'rb').read()
    rows = list(csv.DictReader(open(SRC, encoding='utf-8', newline='')))
    checks = {'rows': len(rows), 'sum_ok': 0, 'avg_ok': 0, 'top4_ok': 0}
    out = []
    tight_by_id = {}
    for r in rows:
        dist = {int(d['ranking']): int(d['count']) for d in json.loads(r['dist_json'])}
        n = sum(dist.values())
        tight_by_id[r['compId']] = max(
            math.ceil(sum(sorted(dist.values(), reverse=True)[:k]) / k)
            for k in range(1, SEATS_PER_GAME + 1))
        if n == int(r['sampleCount']):
            checks['sum_ok'] += 1
        mean = sum(k * v for k, v in dist.items()) / n
        if abs(mean - float(r['avgPlacement'])) < 0.011:
            checks['avg_ok'] += 1
        top4 = 100.0 * sum(dist[k] for k in range(1, 5)) / n if n else 0
        if abs(top4 - float(r['top4Rate'])) < 0.02:
            checks['top4_ok'] += 1
        out.append({'snapshot_time': r['snapshot_time'], 'game': 'jjc', 'version_label': r['gameVersion'],
                    'comp_id': r['compId'], 'name': r['name'], 'sample_count': n,
                    'count_semantics': 'player_seats',
                    'games_lower_bound': math.ceil(n / SEATS_PER_GAME), 'games_upper_bound': n,
                    'avg_placement': round(mean, 4), 'top4_rate': round(top4, 2), 'tier': r['tier'],
                    'source': 'dataj.cc'})
    os.makedirs(os.path.dirname(EXT), exist_ok=True)
    with open(EXT, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['game', 'version_label', 'comp_id', 'name', 'sample_count', 'count_semantics',
                    'games_lower_bound', 'games_upper_bound', 'avg_placement', 'top4_rate', 'tier',
                    'snapshot_time', 'source'])
        for x in out:
            w.writerow([x['game'], x['version_label'], x['comp_id'], x['name'], x['sample_count'],
                        x['count_semantics'], x['games_lower_bound'], x['games_upper_bound'],
                        x['avg_placement'], x['top4_rate'], x['tier'], x['snapshot_time'], x['source']])
    top = max(out, key=lambda x: x['games_lower_bound'])
    top_tight = max(out, key=lambda x: tight_by_id[x['comp_id']])
    meeting = [x for x in out if x['games_lower_bound'] >= TEAM_N_GAMES]
    proven_below = [x for x in out if x['sample_count'] < TEAM_N_GAMES]
    indeterminate = [x for x in out if x['sample_count'] >= TEAM_N_GAMES]
    proven_meeting = [x for x in out if x['games_lower_bound'] >= TEAM_N_GAMES]
    indeterminate.sort(key=lambda x: -x['sample_count'])
    meta = {'source': 'dataj.cc', 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
            'snapshot_time': rows[0]['snapshot_time'], 'version_label': rows[0]['gameVersion'],
            'rows': len(rows),
            'count_semantics': 'player_seats', 'count_basis': COUNT_BASIS,
            'games_total_source': 68799,
            'games_bound_rule': 'games_lower_bound=ceil(sample_count/8); games_upper_bound=sample_count',
            'ci_status': 'invalid_seat_level', 'ci_note': CI_NOTE,
            'version_conclusion': VERSION_CONCLUSION,
            'sample_threshold': {
                'team_n_games': TEAM_N_GAMES,
                'comps_meeting': len(meeting),
                'comps_total': len(out),
                'comps_proven_below': len(proven_below),
                'comps_indeterminate': len(indeterminate),
                'comps_proven_meeting': len(proven_meeting),
                'statement': f'33 套三态：{len(proven_below)} 套可证低于 5,600；'
                             f'{len(indeterminate)} 套区间覆盖 5,600、不可判定；'
                             f'{len(proven_meeting)} 套可证达标。'
                             f'games_lower_bound 最大 {top["games_lower_bound"]:,}（{top["name"]}）；'
                             f'分布紧下界最大 {tight_by_id[top_tight["comp_id"]]:,}（{top_tight["name"]}）。',
                'max_games_lower_bound': {'comp_id': top['comp_id'], 'name': top['name'],
                                          'sample_count': top['sample_count'],
                                          'games_lower_bound': top['games_lower_bound']},
                'max_tight_lower_bound': {'comp_id': top_tight['comp_id'], 'name': top_tight['name'],
                                          'sample_count': top_tight['sample_count'],
                                          'tight_lower_bound': tight_by_id[top_tight['comp_id']]},
                'indeterminate_comps': [{'comp_id': x['comp_id'], 'name': x['name'],
                                         'sample_count': x['sample_count'],
                                         'games_lower_bound': x['games_lower_bound'],
                                         'tight_lower_bound': tight_by_id[x['comp_id']],
                                         'games_upper_bound': x['games_upper_bound']}
                                        for x in indeterminate],
            },
            'checks': checks,
            'caveats': ['非官方站，无 game 显式字段',
                        '版本只认「时间窗内」；标签 19.2 与官方 19.19.3 的对应未证，不得写成官方版本数据',
                        'sampleCount 已核为人次（player_seats），不得当对局数 n 使用',
                        f'样本门槛三态（D46）：{len(proven_below)} 套可证低于 5,600；'
                        f'{len(indeterminate)} 套区间覆盖 5,600、不可判定；'
                        f'{len(proven_meeting)} 套可证达标。下限最高 {top["games_lower_bound"]:,}'
                        f'（ceil(S/8)）／{tight_by_id[top_tight["comp_id"]]:,}（分布紧下界），'
                        '均不是上限；不得写「实际不足 5,600」。',
                        '座位级 CI 已删（invalid_seat_level）',
                        '站点自标「数据范围 高分段」，非全分段口径'],
            'status': 'EXTERNAL_PASS' if checks['sum_ok'] == len(rows) else 'EXTERNAL_FAIL'}
    json.dump({'meta': meta, 'rows': out}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('DATAJ', meta['status'], checks, 'hash', meta['sha256'][:16],
          '| max_lower', top['name'], top['games_lower_bound'],
          '| max_tight', top_tight['name'], tight_by_id[top_tight['comp_id']],
          '| meeting', len(meeting))

    return 0 if meta['status'] == 'EXTERNAL_PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
