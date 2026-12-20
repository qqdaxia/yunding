# -*- coding: utf-8 -*-
"""Riot match-v1 回填 dakgg 独有对局，落 raw/matches_riot，断点续抓。"""
import json
import os
import sys
import time

import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'raw', 'matches_riot')
LOG = os.path.join(ROOT, 'state', 'riot_backfill.jsonl')
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
BASE = 'https://asia.api.riotgames.com/tft/match/v1/matches/KR_%s'
MIN_INTERVAL = 1.2


def key():
    k = open(os.path.join(ROOT, 'state', 'riot.key')).read().strip()
    if not k:
        raise SystemExit('empty riot key')
    return k


def log(rec):
    with open(LOG, 'a') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10 ** 9
    ids = json.load(open(os.path.join(ROOT, 'state', 'dakgg_ids.json')))
    os.makedirs(OUT, exist_ok=True)
    s = requests.Session()
    s.headers.update({'X-Riot-Token': key(), 'User-Agent': CFG['user_agent']})
    done = miss = fail = 0
    last = 0.0
    for n, mid in enumerate(ids, 1):
        p = os.path.join(OUT, 'KR_%s.json' % mid)
        if os.path.exists(p) and os.path.getsize(p) > 500:
            done += 1
            continue
        if done + miss + fail >= limit:
            break
        wait = MIN_INTERVAL - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.time()
        try:
            r = s.get(BASE % mid, timeout=20)
        except Exception as e:
            fail += 1
            log({'id': mid, 'status': 'error', 'err': str(e)[:120]})
            continue
        if r.status_code == 200:
            tmp = p + '.tmp'
            json.dump(r.json(), open(tmp, 'w'))
            os.replace(tmp, p)
            done += 1
            log({'id': mid, 'status': 'ok', 'bytes': len(r.content)})
        elif r.status_code == 404:
            miss += 1
            log({'id': mid, 'status': '404'})
        elif r.status_code in (401, 403):
            print('AUTH_FAIL', r.status_code, r.text[:120], flush=True)
            log({'id': mid, 'status': 'auth_fail', 'code': r.status_code})
            sys.exit(2)
        elif r.status_code == 429:
            ra = int(r.headers.get('Retry-After', '10'))
            log({'id': mid, 'status': '429', 'retry_after': ra})
            time.sleep(ra)
            fail += 1
        else:
            fail += 1
            log({'id': mid, 'status': 'http_%d' % r.status_code})
        if n % 50 == 0:
            print('progress %d/%d done=%d miss=%d fail=%d' % (n, len(ids), done, miss, fail), flush=True)
    print('BACKFILL_END total=%d done=%d miss=%d fail=%d' % (len(ids), done, miss, fail), flush=True)


if __name__ == '__main__':
    main()
