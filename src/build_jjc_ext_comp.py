#!/usr/bin/env python3
"""dataj.cc JJC 外部聚合层 builder（只写 store/dim_v2/fact_jjc_ext_comp.csv）。

粒度：一行 = 一个阵容在一个快照时点的外部聚合指标 → 事实表，故用 fact_ 前缀。
本层是外部聚合，不是官方数据，不参与推荐层、不并入主口径。

口径（见 state/dataj_version_check.md）：
- sampleCount 为人次（player_seats），不是对局数；
  涉及对局数只能给区间 [ceil(S/8), S]。
- 版本标签 version_label=19.2 是站点自报，与官方 19.19.3 的映射未证实。
- 不计算、不输出任何置信区间（样本单位是人次，非独立对局）。
"""
import argparse
import csv
import glob
import hashlib
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
EXT = os.path.join(ROOT, 'store', 'ext', 'dataj_jjc_comp.csv')
OUT = os.path.join(ROOT, 'store', 'dim_v2', 'fact_jjc_ext_comp.csv')

SEATS_PER_GAME = 8
EXPECTED_ROWS = 33

COLUMNS = ['game', 'source', 'version_label', 'comp_id', 'name',
           'sample_count', 'games_lower_bound', 'games_upper_bound',
           'avg_placement', 'top4_rate', 'pick_rate', 'tier', 'snapshot_time',
           'semantics', 'count_unit', 'version_mapping',
           'official_equivalent', 'recommendation_eligible']

# 写死在每一行上的使用边界
GUARDS = {
    'semantics': 'external_aggregate',
    'count_unit': 'player_seats',
    'version_mapping': 'unverified',
    'official_equivalent': 'false',
    'recommendation_eligible': 'false',
}


def latest_raw():
    files = sorted(glob.glob(os.path.join(ROOT, 'raw', 'dataj', '*.csv')))
    if not files:
        raise SystemExit('no raw/dataj snapshot found')
    return files[-1]


def read_rows(path):
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', default=None, help='raw/dataj 快照 CSV；默认取最新')
    ap.add_argument('--ext', default=EXT, help='已派生的 store/ext 表，用于对拍')
    args = ap.parse_args()

    raw_path = args.raw or latest_raw()
    raw = open(raw_path, 'rb').read()
    rows = read_rows(raw_path)
    if len(rows) != EXPECTED_ROWS:
        raise SystemExit('row count %d != %d' % (len(rows), EXPECTED_ROWS))
    ids = [r['compId'] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit('duplicate compId in raw snapshot')

    # 输入对拍：store/ext 必须是同一份 raw 的派生，不允许两套口径悄悄分叉
    ext_rows = {r['comp_id']: r for r in read_rows(args.ext)}
    if set(ext_rows) != set(ids):
        raise SystemExit('ext comp_id set != raw compId set')
    for r in rows:
        e = ext_rows[r['compId']]
        if (e['name'] != r['name']
                or int(e['sample_count']) != int(r['sampleCount'])
                or abs(float(e['avg_placement']) - float(r['avgPlacement'])) > 0.005
                or abs(float(e['top4_rate']) - float(r['top4Rate'])) > 0.005
                or e['tier'] != r['tier']
                or e['snapshot_time'] != r['snapshot_time']):
            raise SystemExit('ext/raw mismatch at comp %s' % r['compId'])

    out = []
    for r in rows:
        n = int(r['sampleCount'])
        out.append({
            'game': 'jjc',
            'source': 'dataj',
            'version_label': r['gameVersion'],
            'comp_id': r['compId'],
            'name': r['name'],
            'sample_count': n,
            'games_lower_bound': math.ceil(n / SEATS_PER_GAME),
            'games_upper_bound': n,
            'avg_placement': r['avgPlacement'],
            'top4_rate': r['top4Rate'],
            'pick_rate': r['pickRate'],
            'tier': r['tier'],
            'snapshot_time': r['snapshot_time'],
            **GUARDS,
        })

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out)

    top = max(out, key=lambda x: x['games_lower_bound'])
    meta = {
        'table': os.path.relpath(OUT, ROOT),
        'raw': os.path.relpath(raw_path, ROOT),
        'raw_sha256': hashlib.sha256(raw).hexdigest(),
        'rows': len(out),
        'sum_sample_count': sum(x['sample_count'] for x in out),
        'snapshot_time': out[0]['snapshot_time'],
        'version_label': out[0]['version_label'],
        'max_games_lower_bound': {'comp_id': top['comp_id'], 'name': top['name'],
                                  'sample_count': top['sample_count'],
                                  'games_lower_bound': top['games_lower_bound']},
        'guards': GUARDS,
    }
    print('BUILD_JJC_EXT_COMP rows=%d sum_sample=%d snapshot=%s -> %s'
          % (meta['rows'], meta['sum_sample_count'], meta['snapshot_time'], meta['table']))
    print('BUILD_META ' + json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
