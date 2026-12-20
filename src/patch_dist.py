"""统计每个 patch 的局数（不做评估）。

发布口径按 CST（UTC+8）时间戳判 patch（与 patch_util 同源）；PT 日期日历仅作参照，
不可用于口径。
"""
import glob, json, os, datetime
from collections import Counter
from patch_util import patch_of

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
PT_REF_CAL = [(datetime.date.fromisoformat(x['start_pt']), x['patch'])
              for x in CFG.get('patch_calendar_pt_reference') or []]


def _timestamps(path=None):
    p = path or os.path.join(ROOT, 'raw', 'matches.json')
    ms = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else []
    return [(m.get('info') or {}).get('game_datetime', 0) for m in ms]


def distribution(path=None):
    """发布口径：CST。"""
    return dict(Counter(patch_of(ts) for ts in _timestamps(path)))


def distribution_pt_reference(path=None):
    """参照口径：洛杉矶日期。只用于对照，不得用于判级或计数。"""
    def _pt(ms):
        d = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone(datetime.timedelta(hours=-8))).date()
        cur = 'before'
        for start, p in sorted(PT_REF_CAL):
            if d >= start:
                cur = p
        return cur
    return dict(Counter(_pt(ts) for ts in _timestamps(path)))


def main():
    fs = glob.glob(os.path.join(ROOT, 'raw', 'matches', '*.json'))
    if not fs:
        items = _timestamps()
    else:
        items = []
        for p in fs:
            try:
                items.append((json.load(open(p, encoding='utf-8')).get('info') or {}).get('game_datetime', 0))
            except Exception:
                pass
    c = Counter(patch_of(ts) for ts in items)
    total = sum(c.values())
    top = c.most_common(1)[0] if c else ('none', 0)
    print('files', len(items), 'patches(CST)', dict(c), 'dominant', top[0], '%.1f%%' % (100 * top[1] / total if total else 0))
    print('参照(PT，不可用于口径)', dict(distribution_pt_reference()))


if __name__ == '__main__':
    main()
