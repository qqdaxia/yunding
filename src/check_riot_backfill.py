# -*- coding: utf-8 -*-
"""只读核对回填进度。"""
import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ids = json.load(open(os.path.join(ROOT, 'state', 'dakgg_ids.json')))
d = os.path.join(ROOT, 'raw', 'matches_riot')
have = sum(1 for mid in ids if os.path.exists(os.path.join(d, 'KR_%s.json' % mid)))
conf = []
p = os.path.join(ROOT, 'state', 'backfill_conflicts.json')
if os.path.exists(p):
    conf = json.load(open(p))
print('RIOT_BACKFILL total=%d files=%d missing=%d conflicts=%d' % (len(ids), have, len(ids) - have, len(conf)))
