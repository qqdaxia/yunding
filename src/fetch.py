"""抓取层：只写 raw，不做解析。可重复执行，已存在的 raw 文件跳过。"""
import json, os, sys, time, urllib.request, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp  # noqa: E402

CFG = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'config.json')))
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw')
KEY = os.environ.get('RGAPI_KEY', '')
UA = CFG['user_agent']


def get(url, path):
    if os.path.exists(path):
        return json.load(open(path))
    req = urllib.request.Request(url, headers={'X-Riot-Token': KEY, 'User-Agent': UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10); continue
            if e.code in (401, 403):
                print('AUTH_FAIL %d：密钥失效或无权限，跳过抓取，沿用现有 raw' % e.code)
                raise SystemExit(0)
            raise SystemExit(f'{e.code} {url} {e.read()[:200]!r}')
    else:
        raise SystemExit('retry exhausted ' + url)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(data, open(path, 'w'))
    time.sleep(CFG['request_interval_sec'])
    return data


def main():
    if not KEY:
        print('RGAPI_KEY 未设置：跳过抓取，直接用现有 raw 跑 store/eval')
        return 0
    puuids = []
    for tier in CFG['tiers']:
        p = os.path.join(RAW, f'league_{tier}.json')
        d = get(f"https://{CFG['platform']}.api.riotgames.com/tft/league/v1/{tier}?queue=RANKED_TFT", p)
        ent = sorted(d.get('entries', []), key=lambda e: -e.get('leaguePoints', 0))
        puuids += [e['puuid'] for e in ent[:CFG['max_players_per_tier']]]
        print(tier, len(d.get('entries', [])), 'taken', min(len(ent), CFG['max_players_per_tier']))
    ids = []
    for p in dict.fromkeys(puuids):
        pth = os.path.join(RAW, 'by_puuid', p + '.json')
        d = get(f"https://{CFG['regional']}.api.riotgames.com/tft/match/v1/matches/by-puuid/{p}/ids"
                f"?count={CFG['matches_per_player']}&queue=1100", pth)
        ids += d
    uniq = list(dict.fromkeys(ids))[:CFG['match_limit']]
    print('puuids', len(set(puuids)), 'unique matches', len(uniq))
    out = os.path.join(RAW, 'matches.json')
    if os.path.exists(out):
        print('matches.json 已存在，跳过详情抓取')
        return 0
    ms = []
    for i, mid in enumerate(uniq, 1):
        ms.append(get(f"https://{CFG['regional']}.api.riotgames.com/tft/match/v1/matches/{mid}", os.path.join(RAW, '_tmp', mid + '.json')))
        if i % 25 == 0:
            print('fetched', i)
    lock = rp.FileLock(rp.merge_lock_path(os.path.join(ROOT, 'state')), wait_sec=0, role='fetch')
    try:
        with lock:
            rp.atomic_write_bytes(out, json.dumps(ms).encode('utf-8'))
    except rp.LockBusyError as e:
        print('MERGE_LOCK_BUSY %s' % e, flush=True)
        return 3
    print('DONE', len(ms))
    return 0


if __name__ == '__main__':
    sys.exit(main())
