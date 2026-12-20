"""对 raw/matches/*.json 做质量抽检（合并前）。"""
import glob, json, os, collections

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
files = sorted(glob.glob(os.path.join(ROOT, 'raw', 'matches', '*.json')))
bad = collections.Counter(); sets = collections.Counter(); queues = collections.Counter()
aug = 0; n = 0; players = 0
for p in files:
    try:
        d = json.load(open(p, encoding='utf-8'))
    except Exception:
        bad['unparsable'] += 1; continue
    info = d.get('info') or {}
    ps = info.get('participants') or []
    n += 1; players += len(ps)
    sets[info.get('tft_set_number')] += 1
    queues[info.get('queue_id')] += 1
    if len(ps) != 8: bad['players_not_8'] += 1
    for x in ps:
        if x.get('augments'): aug += 1
print('files', len(files), 'parsed', n, 'players', players)
print('sets', dict(sets), 'queues', dict(queues))
print('players_with_augments', aug, '/', players)
print('bad', dict(bad) or 'none')
