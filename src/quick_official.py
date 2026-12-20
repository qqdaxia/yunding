"""快线：抓官方六张榜 -> store/official/ -> reports/quick.html（exploratory）。"""
import json, os, csv, datetime, hashlib, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'store', 'official')
REP = os.path.join(ROOT, 'reports')
URL = 'https://mlol.qt.qq.com/go/exploit/proxy'
ALIASES = ['tft_hero_rank', 'tft_trait_rank', 'tft_equip_rank', 'tft_two_equip_rank',
           'tft_three_equip_rank', 'tft_lineup_rank', 'tft_match_overview', 'tft_recent_versions']
VERSION = os.environ.get('TFT_VERSION', '19.2.6144448')


def call(alias, day, limit=100, tier=''):
    body = {"req_alias": alias, "version_id": "v1",
            "req_params": {"version": VERSION, "stime": day, "etime": day, "tier": tier, "level": "",
                           "emblemCount": "", "artifactCount": "", "radiantCount": "", "threeStarCount": "",
                           "filterOptions": "", "queueId": "[\"1100\"]", "minSampleSize": "1",
                           "limit": str(limit), "unitType": ""}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read()


def rows_of(raw):
    d = json.loads(raw.decode())
    data = d.get('data')
    rows = data if isinstance(data, list) else ([v for v in (data or {}).values() if isinstance(v, list)] or [[]])[0]
    if not rows and isinstance(data, dict):
        rows = [data]
    return d, rows


def main():
    day = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
    os.makedirs(OUT, exist_ok=True); os.makedirs(REP, exist_ok=True)
    prev = {}
    mp = os.path.join(OUT, '_meta.json')
    if os.path.exists(mp):
        try:
            prev = json.load(open(mp, encoding='utf-8'))
        except Exception:
            prev = {}
    meta = {'date': day, 'version': VERSION, 'fetched_at': datetime.datetime.now().isoformat(timespec='seconds'), 'files': {}}
    empty = []
    for a in ALIASES:
        try:
            raw = call(a, day)
        except Exception as e:
            meta['files'][a] = {'error': str(e)}; empty.append(a); continue
        d, rows = rows_of(raw)
        rows = [r for r in rows if isinstance(r, dict)]
        if not rows:
            # 空响应不覆盖已有数据：新的一天刚开头，代理常还没聚合出数据
            meta['files'][a] = {'error': 'empty', 'bytes': len(raw)}; empty.append(a); continue
        if a == 'tft_match_overview' and not int(float(rows[0].get('total_games') or 0)):
            # 新的一天尚未结算：总览会返回一行全 0，同样不能覆盖
            meta['files'][a] = {'error': 'zero_games', 'bytes': len(raw)}; empty.append(a); continue
        p = os.path.join(OUT, a + '.json'); open(p, 'wb').write(raw)
        meta['files'][a] = {'bytes': len(raw), 'rows': len(rows), 'sha256': hashlib.sha256(raw).hexdigest()[:16]}
        with open(os.path.join(OUT, a + '.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r}))
            w.writeheader(); [w.writerow(r) for r in rows]
    # 分段总览：同一代理的 tier 过滤（2+/3+/4+/5+/6+/7+，空=全段）
    # 当天还没结算时，分段榜回退到上一有效日，并记录日期
    seg_day = day
    if 'tft_match_overview' in empty:
        seg_day = (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat()
    seg = []
    for t, label in (('5+', '翡翠及以上'), ('6+', '钻石及以上'), ('7+', '大师及以上')):
        try:
            raw = call('tft_match_overview', seg_day, tier=t)
            d, rows = rows_of(raw)
            rows = [x for x in rows if isinstance(x, dict)]
        except Exception as e:
            meta.setdefault('tier_errors', {})[t] = str(e)[:60]
            continue
        if not rows or not int(float(rows[0].get('total_games') or 0)):
            continue
        r = dict(rows[0]); r['tier'] = t; r['tier_label'] = label
        seg.append(r)
    if seg:
        with open(os.path.join(OUT, 'tft_tier_overview.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=['tier', 'tier_label', 'total_games', 'avg_rank', 'avg_level',
                                              'top1_cnt', 'top4_cnt', 'rank_dist', 'level_dist'])
            w.writeheader(); [w.writerow({k: r.get(k, '') for k in w.fieldnames}) for r in seg]
        meta['tier_overview_rows'] = len(seg)
        meta['tier_date'] = seg_day
    if empty:
        meta['empty_alias'] = empty
    # 主表没刷新就别把日期改成今天，否则闸门会把旧数据当新数据
    if 'tft_hero_rank' in empty and prev.get('date'):
        meta['date'] = prev['date']
        meta['carried_from'] = prev['date']
        meta['stale_reason'] = 'hero_rank_empty'
    json.dump(meta, open(mp, 'w'), ensure_ascii=False, indent=1)
    hp = os.path.join(OUT, 'tft_hero_rank.csv')
    if os.path.exists(hp) and 'tft_hero_rank' not in empty:
        hd = os.path.join(OUT, 'history'); os.makedirs(hd, exist_ok=True)
        open(os.path.join(hd, day + '.csv'), 'w', encoding='utf-8').write(open(hp, encoding='utf-8').read())
    total = 0
    for a in ('tft_hero_rank', 'tft_trait_rank'):
        p = os.path.join(OUT, a + '.csv')
        rows = list(csv.DictReader(open(p, encoding='utf-8'))) if os.path.exists(p) else []
        if rows and 'total' in rows[0]:
            total = max(total, max(int(float(r['total'])) for r in rows if r.get('total')))
    print('quick official done', day, VERSION, 'rows', {k: v.get('rows') for k, v in meta['files'].items()}, 'total', total)


if __name__ == '__main__':
    main()
