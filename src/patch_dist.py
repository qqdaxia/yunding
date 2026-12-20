"""按游戏时间换算洛杉矶日期，统计每个 patch 的局数（不做评估）。"""
import glob, json, os, datetime
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
CAL = [(datetime.date.fromisoformat(x['start_pt']), x['patch']) for x in CFG['patch_calendar']]


def patch_of(ms):
    d = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone(datetime.timedelta(hours=-8))).date()
    cur = 'before'
    for start, p in sorted(CAL):
        if d >= start:
            cur = p
    return cur


def distribution(path=None):
    p = path or os.path.join(ROOT, 'raw', 'matches.json')
    ms = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else []
    c = Counter(patch_of((m.get('info') or {}).get('game_datetime', 0)) for m in ms)
    return dict(c)


def main():
    fs = glob.glob(os.path.join(ROOT, 'raw', 'matches', '*.json'))
    if not fs:
        ms = json.load(open(os.path.join(ROOT, 'raw', 'matches.json'), encoding='utf-8'))
        items = [(m.get('info') or {}) for m in ms]
    else:
        items = []
        for p in fs:
            try:
                items.append((json.load(open(p, encoding='utf-8')).get('info') or {}))
            except Exception:
                pass
    c = Counter(patch_of(i.get('game_datetime', 0)) for i in items)
    total = sum(c.values())
    top = c.most_common(1)[0] if c else ('none', 0)
    print('files', len(items), 'patches', dict(c), 'dominant', top[0], '%.1f%%' % (100 * top[1] / total if total else 0))


if __name__ == '__main__':
    main()
