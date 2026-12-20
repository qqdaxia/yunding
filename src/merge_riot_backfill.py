# -*- coding: utf-8 -*-
"""官方回填并入语料：逐场对拍一致才替换 dakgg。"""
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
    return str(meta.get('match_id') or '').startswith('KR_') and 'dakgg' not in str(meta.get('source') or '')


def sig(info):
    out = {}
    for p in info.get('participants') or []:
        out[p['placement']] = tuple(sorted((u['character_id'], tuple(sorted(u.get('itemNames') or []))) for u in p.get('units') or []))
    return out


def verify(dak, off):
    di, oi = dak.get('info') or {}, off.get('info') or {}
    if abs(int(di['game_datetime']) - int(oi['game_datetime'])) > 120000:
        return 'game_datetime'
    if abs(float(di['game_length']) - float(oi['game_length'])) > 2:
        return 'game_length'
    if sig(di) != sig(oi):
        return 'board'
    return ''


def main():
    lock = rp.FileLock(rp.merge_lock_path(os.path.join(ROOT, 'state')), wait_sec=0, role='merge_riot_backfill')
    try:
        return _main_locked(lock)
    except rp.LockBusyError as e:
        print('MERGE_LOCK_BUSY %s' % e, flush=True)
        return 3


def _main_locked(lock):
  with lock:
    mp = os.path.join(RAW, 'matches.json')
    ms = json.load(open(mp))
    chosen = {}
    for m in ms:
        mid = canon((m.get('metadata') or {}).get('match_id') or (m.get('info') or {}).get('matchId'))
        if not mid:
            continue
        prev = chosen.get(mid)
        if prev is None or (is_official(m) and not is_official(prev)):
            chosen[mid] = m
    ids = json.load(open(os.path.join(ROOT, 'state', 'dakgg_ids.json')))
    remain, ok_n, missing, conflicts = [], 0, 0, []
    for mid in ids:
        p = os.path.join(RAW, 'matches_riot', 'KR_%s.json' % mid)
        cur = chosen.get(mid)
        if cur is not None and is_official(cur):
            continue
        if not os.path.exists(p):
            remain.append(mid)
            missing += 1
            continue
        try:
            off = json.load(open(p))
        except Exception:
            remain.append(mid)
            missing += 1
            continue
        reason = verify(cur, off) if cur else 'no_dakgg_record'
        if reason:
            conflicts.append({'id': mid, 'reason': reason})
            remain.append(mid)
            continue
        off.setdefault('metadata', {})['match_id'] = 'KR_' + mid
        chosen[mid] = off
        ok_n += 1
    ms = list(chosen.values())
    tmp = mp + '.tmp'
    json.dump(ms, open(tmp, 'w'))
    os.replace(tmp, mp)
    remain = sorted(remain)
    json.dump(remain, open(os.path.join(ROOT, 'state', 'dakgg_ids.json'), 'w'), ensure_ascii=False)
    json.dump(conflicts, open(os.path.join(ROOT, 'state', 'backfill_conflicts.json'), 'w'), ensure_ascii=False, indent=1)
    out = {'verified_replaced': ok_n, 'remaining_external': len(remain), 'missing': missing,
           'conflicts': len(conflicts), 'corpus': len(ms)}
    json.dump(out, open(os.path.join(ROOT, 'state', 'merge_backfill.json'), 'w'), ensure_ascii=False, indent=1)
    print('MERGE', json.dumps(out, ensure_ascii=False), flush=True)
    if conflicts:
        print('conflict first', conflicts[:3], flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
