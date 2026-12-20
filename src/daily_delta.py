"""按日快照算纯日环比（同名棋子 avg_rank 差）。少于两天则明确报 SINGLE_DAY。"""
import csv, glob, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
H = os.path.join(ROOT, 'store', 'official', 'history')
OUT = os.path.join(ROOT, 'store', 'official', 'daily_delta.csv')


def load(p):
    return {r['unit_id']: r for r in csv.DictReader(open(p, encoding='utf-8')) if r.get('unit_id')}


def main():
    fs = sorted(glob.glob(os.path.join(H, '*.csv')))
    if len(fs) < 2:
        print('SINGLE_DAY', len(fs), 'snapshot(s)'); return
    a, b = load(fs[-2]), load(fs[-1])
    rows = []
    for k in set(a) & set(b):
        try:
            d = float(b[k]['avg_rank']) - float(a[k]['avg_rank'])
        except Exception:
            continue
        rows.append((k, round(d, 3), b[k]['avg_rank'], b[k]['unit_s']))
    rows.sort(key=lambda x: x[1])
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['unit_id', 'delta_avg', 'avg_rank', 'sample'])
        w.writerows(rows)
    print('DELTA', os.path.basename(fs[-2]), '->', os.path.basename(fs[-1]), 'rows', len(rows))
    print('up', rows[:3]); print('down', rows[-3:])


if __name__ == '__main__':
    main()
