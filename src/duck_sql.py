# -*- coding: utf-8 -*-
"""duckdb 交叉核对最新快照。"""
import glob
import json
import os

import duckdb
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SNAP = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))[-1]
UNITS = os.path.join(SNAP, 'units.csv')
OUT = os.path.join(ROOT, 'store', 'agg_units_duckdb.csv')


def main():
    con = duckdb.connect()
    ids = json.load(open(os.path.join(ROOT, 'eval', 'slice.json'), encoding='utf-8'))['match_ids']
    con.register('sl', pd.DataFrame({'match_id': ids}))
    q = """
    SELECT u.character_id AS unit, count(*) AS n,
           round(avg(u.placement), 4) AS avg_placement,
           round(avg(CASE WHEN u.placement <= 4 THEN 1.0 ELSE 0.0 END), 4) AS top4
    FROM read_csv_auto(?, union_by_name=true) u
    JOIN sl USING (match_id)
    GROUP BY 1 HAVING count(*) >= 60 ORDER BY avg_placement
    """
    df = con.execute(q, [UNITS]).fetchdf()
    df.to_csv(OUT, index=False)
    m = json.load(open(os.path.join(ROOT, 'eval', 'metrics.json'), encoding='utf-8'))
    ev = m.get('units')
    if isinstance(ev, list):
        ev = {d.get('key') or d.get('unit') or d.get('name'): d for d in ev}
    diff = []
    for _, r in df.iterrows():
        e = ev.get(r['unit'])
        if not e:
            diff.append((r['unit'], 'missing_in_eval')); continue
        if abs(float(e['avg']) - float(r['avg_placement'])) > 1e-3:
            diff.append((r['unit'], e['avg'], float(r['avg_placement'])))
    print('duckdb units %d, eval units %d, mismatches %d' % (len(df), len(ev), len(diff)))
    if diff:
        print('first:', diff[:5]); raise SystemExit(1)


if __name__ == '__main__':
    main()
