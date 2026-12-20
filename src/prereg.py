"""校验预注册表：id 唯一、状态合法、阈值与最小样本齐全。"""
import csv, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = os.path.join(ROOT, 'experiments', 'registry.csv')
OK = {'registered', 'running', 'done', 'rejected'}


def main():
    rows = list(csv.DictReader(open(P, encoding='utf-8')))
    ids = [r['id'] for r in rows]
    bad = []
    if len(ids) != len(set(ids)):
        bad.append('duplicate id')
    for r in rows:
        if r['status'] not in OK:
            bad.append('bad status ' + r['id'])
        if not r['threshold'] or not r['min_n']:
            bad.append('missing threshold ' + r['id'])
        if int(r['min_n']) < 5600:
            bad.append('min_n below gate ' + r['id'])
    print('PREREG', 'OK' if not bad else 'FAIL', 'N=%d' % len(rows), '|', '; '.join(bad))
    if bad:
        sys.exit(1)


if __name__ == '__main__':
    main()
