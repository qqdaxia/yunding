"""监听国服版本号。出现新版本 exit 2，供 shell 触发快线；无变化 exit 0。

数据源：国服官方代理 tft_recent_versions（与逐局数据不同源）。
"""
import json, os, sys, datetime, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
STATE = os.path.join(ROOT, 'state', 'last_versions.json')
OUT = os.path.join(ROOT, 'store', 'official', 'recent_versions.json')
URL = 'https://mlol.qt.qq.com/go/exploit/proxy'


def fetch(day):
    body = {"req_alias": "tft_recent_versions", "version_id": "v1",
            "req_params": {"version": "", "stime": day, "etime": day, "tier": "", "level": "",
                           "emblemCount": "", "artifactCount": "", "radiantCount": "", "threeStarCount": "",
                           "filterOptions": "", "queueId": "[\"1100\"]", "minSampleSize": "1",
                           "limit": "20", "unitType": ""}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main():
    day = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
    raw = fetch(day)
    d = json.loads(raw.decode())
    lst = (d.get('data') or {}).get('list') or []
    versions = [x['version_id'] for x in lst if x.get('version_id')]
    if not versions:
        print('NO_DATA', d.get('msg'), d.get('err_msg')); sys.exit(1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, 'wb').write(raw)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    prev = json.load(open(STATE)) if os.path.exists(STATE) else None
    if prev is None:
        json.dump({'versions': versions, 'baseline_at': day}, open(STATE, 'w'), ensure_ascii=False, indent=1)
        print('BASELINE', versions[:3]); sys.exit(0)
    new = [v for v in versions if v not in prev['versions']]
    if new:
        prev['versions'] = sorted(set(prev['versions']) | set(versions))
        json.dump(prev, open(STATE, 'w'), ensure_ascii=False, indent=1)
        print('NEW_VERSION', new); sys.exit(2)
    print('NO_CHANGE', versions[0])


if __name__ == '__main__':
    main()
