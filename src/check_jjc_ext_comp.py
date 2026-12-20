#!/usr/bin/env python3
"""dataj.cc JJC 外部聚合层只读校验。

只读 store/dim_v2/fact_jjc_ext_comp.csv 与 raw 快照，不写 store、不改任何表；
校验结果写 state/jjc_ext_comp_check.json。

校验项：
- 33/33 行；与 raw、与 store/ext 逐行 comp_id 对齐；
- 每行 8 个名次桶齐全，Σcount == sample_count；
- avg_placement 复算误差 ≤ 0.005；top4_rate 复算误差 ≤ 0.005；
- games_lower_bound == ceil(sample/8)，games_upper_bound == sample；
- 使用边界列逐行写死（external_aggregate / player_seats / unverified / false / false）；
- 不出现任何 CI 字段，不重算区间。
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TABLE = os.path.join(ROOT, 'store', 'dim_v2', 'fact_jjc_ext_comp.csv')
EXT = os.path.join(ROOT, 'store', 'ext', 'dataj_jjc_comp.csv')
RAW = os.path.join(ROOT, 'raw', 'dataj', '2026-12-20T0701_jjc_19.2.csv')
OUT = os.path.join(ROOT, 'state', 'jjc_ext_comp_check.json')

EXPECTED_ROWS = 33
SEATS_PER_GAME = 8
ERR_TOL = 0.005

GUARDS = {
    'semantics': 'external_aggregate',
    'count_unit': 'player_seats',
    'version_mapping': 'unverified',
    'official_equivalent': 'false',
    'recommendation_eligible': 'false',
}


def read_rows(path):
    with open(path, encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def sha256(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--table', default=TABLE)
    ap.add_argument('--raw', default=RAW)
    ap.add_argument('--ext', default=EXT)
    args = ap.parse_args()

    fields, table = read_rows(args.table)
    _, raw_rows = read_rows(args.raw)
    _, ext_rows = read_rows(args.ext)

    errors = []
    checks = {
        'rows': len(table),
        'expected_rows': EXPECTED_ROWS,
        'sum_buckets_ok': 0,
        'avg_ok': 0,
        'top4_ok': 0,
        'bounds_ok': 0,
        'pick_rate_ok': 0,
        'guards_ok': 0,
        'ci_fields_present': sorted(f for f in fields
                                    if f.startswith('ci_') or f == 'avg_ci95'),
    }

    if len(table) != EXPECTED_ROWS:
        errors.append('row count %d != %d' % (len(table), EXPECTED_ROWS))
    if len(raw_rows) != EXPECTED_ROWS:
        errors.append('raw row count %d != %d' % (len(raw_rows), EXPECTED_ROWS))

    raw_by_id = {r['compId']: r for r in raw_rows}
    ext_by_id = {r['comp_id']: r for r in ext_rows}
    table_ids = [r['comp_id'] for r in table]
    if len(set(table_ids)) != len(table_ids):
        errors.append('duplicate comp_id in table')
    if set(table_ids) != set(raw_by_id):
        errors.append('comp_id set != raw compId set')
    if set(table_ids) != set(ext_by_id):
        errors.append('comp_id set != ext comp_id set')

    guard_bad = []
    max_avg_err = 0.0
    max_top4_err = 0.0
    max_avg_at = None
    max_top4_at = None

    for row in table:
        cid = row['comp_id']
        if cid not in raw_by_id:
            continue
        src = raw_by_id[cid]

        # 1) 8 档齐全且合计等于 sample_count
        dist = {int(d['ranking']): int(d['count']) for d in json.loads(src['dist_json'])}
        n = int(row['sample_count'])
        if set(dist) != set(range(1, 9)) or sum(dist.values()) != n:
            errors.append('comp %s bucket sum %d != sample_count %d'
                          % (cid, sum(dist.values()), n))
        else:
            checks['sum_buckets_ok'] += 1

        # 2) avg 复算误差（不重算 CI）
        avg_err = abs(sum(k * v for k, v in dist.items()) / n - float(row['avg_placement']))
        if avg_err <= ERR_TOL:
            checks['avg_ok'] += 1
        else:
            errors.append('comp %s avg err %.6f > %.3f' % (cid, avg_err, ERR_TOL))
        if avg_err > max_avg_err:
            max_avg_err, max_avg_at = avg_err, cid

        # 3) top4 复算误差
        top4 = 100.0 * sum(dist[k] for k in range(1, 5)) / n
        top4_err = abs(top4 - float(row['top4_rate']))
        if top4_err <= ERR_TOL:
            checks['top4_ok'] += 1
        else:
            errors.append('comp %s top4 err %.6f > %.3f' % (cid, top4_err, ERR_TOL))
        if top4_err > max_top4_err:
            max_top4_err, max_top4_at = top4_err, cid

        # 4) 对局数区间上下限
        if (int(row['games_lower_bound']) == math.ceil(n / SEATS_PER_GAME)
                and int(row['games_upper_bound']) == n):
            checks['bounds_ok'] += 1
        else:
            errors.append('comp %s games bound wrong' % cid)

        # 5) 与 raw/ext 的字段一致性
        if (row['name'] != src['name']
                or int(row['sample_count']) != int(src['sampleCount'])
                or row['avg_placement'] != src['avgPlacement']
                or row['top4_rate'] != src['top4Rate']
                or row['tier'] != src['tier']
                or row['snapshot_time'] != src['snapshot_time']
                or row['version_label'] != src['gameVersion']):
            errors.append('comp %s fields != raw' % cid)
        if abs(float(row['pick_rate']) - float(src['pickRate'])) > 1e-9:
            errors.append('comp %s pick_rate != raw' % cid)
        else:
            checks['pick_rate_ok'] += 1

        # 6) 使用边界写死
        bad = [k for k, v in GUARDS.items() if row.get(k) != v]
        if row['game'] != 'jjc' or bad:
            guard_bad.append({'comp_id': cid, 'game': row['game'], 'bad_guards': bad})
        else:
            checks['guards_ok'] += 1

    if guard_bad:
        errors.append('guard columns violated: %s' % guard_bad[:5])
    if checks['ci_fields_present']:
        errors.append('CI fields present: %s' % checks['ci_fields_present'])

    total_checks = len(table)
    all_ok = all(checks[k] == total_checks for k in
                 ('sum_buckets_ok', 'avg_ok', 'top4_ok', 'bounds_ok',
                  'pick_rate_ok', 'guards_ok'))
    if not all_ok:
        errors.append('not all per-row checks passed')

    checks.update({
        'err_tolerance': ERR_TOL,
        'max_avg_err': round(max_avg_err, 6),
        'max_avg_err_comp': max_avg_at,
        'max_top4_err': round(max_top4_err, 6),
        'max_top4_err_comp': max_top4_at,
        'sum_sample_count': sum(int(r['sample_count']) for r in table),
        'sum_games_lower_bound': sum(int(r['games_lower_bound']) for r in table),
        'max_games_lower_bound': max(int(r['games_lower_bound']) for r in table),
        'ci_recomputed': False,
        'errors': errors,
        'status': 'EXTERNAL_PASS' if not errors else 'EXTERNAL_FAIL',
    })
    report = {
        'table': os.path.relpath(args.table, ROOT),
        'table_sha256': sha256(args.table),
        'raw': os.path.relpath(args.raw, ROOT),
        'raw_sha256': sha256(args.raw),
        'ext': os.path.relpath(args.ext, ROOT),
        'guards': GUARDS,
        'constraints': [
            '版本标签 19.2 为站点自报，与官方 19.19.3 的映射未证实',
            'sampleCount 为人次（player_seats），不是对局数；对局数只给 [ceil(S/8), S] 区间',
            '不得写成官方 19.19.3 数据，不得与官方胜率/口径混用',
            '不得进入推荐层；不参与判级，不重算 CI',
        ],
        'checks': checks,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(report, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print('JJC_EXT_COMP_CHECK %s rows %d/%d buckets %d avg %d top4 %d bounds %d '
          'pick %d guards %d | max_avg_err %.6f max_top4_err %.6f | ci %d'
          % (checks['status'], len(table), EXPECTED_ROWS,
             checks['sum_buckets_ok'], checks['avg_ok'], checks['top4_ok'],
             checks['bounds_ok'], checks['pick_rate_ok'], checks['guards_ok'],
             max_avg_err, max_top4_err, len(checks['ci_fields_present'])))
    if errors:
        print('ERRORS ' + json.dumps(errors, ensure_ascii=False))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
