"""合并后的硬过滤：只留 queue=1100、set=19、8 人整局。"""
import json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = os.path.join(ROOT, 'raw', 'matches.json')


def ok(d):
    i = d.get('info') or {}
    return i.get('queue_id') == 1100 and i.get('tft_set_number') == 19 and len(i.get('participants') or []) == 8


def main():
    ms = json.load(open(P, encoding='utf-8'))
    keep = [d for d in ms if ok(d)]
    drop = len(ms) - len(keep)
    json.dump(keep, open(P, 'w', encoding='utf-8'))
    print('filter_raw', len(ms), '->', len(keep), 'dropped', drop)


if __name__ == '__main__':
    main()
