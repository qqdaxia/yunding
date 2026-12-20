# -*- coding: utf-8 -*-
"""导入 dakgg 19.2 回捞 JSONL，按规范化主键与既有官方语料合并（官方优先）。"""
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw')


def canon(mid):
    s = str(mid or '').strip()
    return s[3:] if s.startswith('KR_') else s


def is_official(m):
    meta = m.get('metadata') or {}
    mid = str(meta.get('match_id') or '')
    src = str(meta.get('source') or '')
    return mid.startswith('KR_') and 'dakgg' not in src


def ok(d):
    i = d.get('info') or {}
    if i.get('queue_id') != 1100 or i.get('tft_set_number') != 19:
        return False
    if len(i.get('participants') or []) != 8:
        return False
    return sorted(p.get('placement') for p in i['participants']) == list(range(1, 9))


def main():
    lock = rp.FileLock(rp.merge_lock_path(os.path.join(ROOT, 'state')), wait_sec=0, role='import_dakgg')
    try:
        return _main_locked(lock)
    except rp.LockBusyError as e:
        print('MERGE_LOCK_BUSY %s' % e, flush=True)
        return 3


def _main_locked(lock):
  with lock:
    src = sys.argv[1]
    path = os.path.join(RAW, 'matches.json')
    chosen = {}
    old_n = 0
    if os.path.exists(path):
        old = json.load(open(path))
        old_n = len(old)
        for m in old:
            mid = canon((m.get('metadata') or {}).get('match_id') or (m.get('info') or {}).get('matchId'))
            if not mid:
                continue
            prev = chosen.get(mid)
            if prev is None or (is_official(m) and not is_official(prev)):
                chosen[mid] = m
    stats = {'lines': 0, 'invalid': 0, 'dup_official': 0, 'dup_internal': 0, 'unique': 0}
    op = gzip.open(src, 'rt', encoding='utf-8') if src.endswith('.gz') else open(src, encoding='utf-8')
    for line in op:
        line = line.strip()
        if not line:
            continue
        stats['lines'] += 1
        try:
            d = json.loads(line)
        except Exception:
            stats['invalid'] += 1
            continue
        mid = canon((d.get('metadata') or {}).get('match_id'))
        if not mid or not ok(d):
            stats['invalid'] += 1
            continue
        d['metadata']['match_id'] = mid
        d['metadata']['source'] = 'dakgg'
        d.setdefault('info', {})['matchId'] = 'KR_' + mid
        prev = chosen.get(mid)
        if prev is not None:
            stats['dup_official' if is_official(prev) else 'dup_internal'] += 1
            continue
        chosen[mid] = d
        stats['unique'] += 1
    ms = list(chosen.values())
    tmp = path + '.tmp'
    json.dump(ms, open(tmp, 'w'))
    os.replace(tmp, path)
    dakgg_ids = sorted(k for k, v in chosen.items() if not is_official(v))
    json.dump(dakgg_ids, open(os.path.join(ROOT, 'state', 'dakgg_ids.json'), 'w'), ensure_ascii=False)
    out = dict(stats, old=old_n, corpus=len(ms), dakgg_remaining=len(dakgg_ids))
    json.dump(out, open(os.path.join(ROOT, 'state', 'import_dakgg.json'), 'w'), ensure_ascii=False, indent=1)
    print('IMPORT', json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
