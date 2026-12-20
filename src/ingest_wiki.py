"""抓 LoL Wiki 的 Set 19 棋子基础属性表，落 raw 并解析成 store CSV。

来源：https://wiki.leagueoflegends.com/en-us/TFT:List_of_champions/Base_statistics/Set_19
许可：CC BY-SA 3.0（页面底部），发布需署名 + 同协议。
抓取：该站对 Python urllib 返回 403 挑战页，必须用 curl --http2 + 浏览器 UA。
"""
import re, json, hashlib, os, datetime, csv, html
from wikifetch import get as wget

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'wiki')
OUT = os.path.join(ROOT, 'store', 'wiki')
os.makedirs(RAW, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

URL = 'https://wiki.leagueoflegends.com/en-us/TFT:List_of_champions/Base_statistics/Set_19'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
RAW_PATH = os.path.join(RAW, 'set19_base_stats.html')


def fetch():
    data, how = wget(URL, RAW_PATH)
    print('fetch', how, len(data))
    return data


def clean(x):
    x = re.sub(r'<[^>]+>', '', x)
    x = html.unescape(x)
    return re.sub(r'\s+', ' ', x).strip()


def parse(data):
    t = data.decode('utf-8', 'ignore')
    tables = re.findall(r'<table.*?</table>', t, flags=re.S)
    target = None
    for tab in tables:
        heads = [clean(h) for h in re.findall(r'<th[^>]*>(.*?)</th>', tab, flags=re.S)]
        if 'Champions' in heads and 'HP' in heads and 'Star' in heads:
            target = (tab, heads)
            break
    if not target:
        raise SystemExit('未找到基础属性表')
    tab, heads = target
    # 以第一张全量表的表头为准
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', tab, flags=re.S)
    out = []
    for r in rows:
        cells = [clean(c) for c in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', r, flags=re.S)]
        if len(cells) != 13 or cells[0] in ('Champions', ''):
            continue
        name, cost, setid, star, hp, dps, ad, as_, ar, mr, smp, mp, rng = cells
        try:
            rec = dict(
                name=name,
                cost=int(re.sub(r'[^0-9]', '', cost) or 0),
                set=int(re.sub(r'[^0-9]', '', setid) or 0),
                star=star.count('⭐') or int(re.sub(r'[^0-9]', '', star) or 0),
                hp=float(hp), dps=float(dps), ad=float(ad), attack_speed=float(as_),
                armor=float(ar), mr=float(mr), start_mana=float(smp), mana=float(mp),
                attack_range=float(rng),
            )
        except ValueError:
            continue
        out.append(rec)
    return heads, out


def ratio_check(rows):
    by = {}
    for r in rows:
        by.setdefault(r['name'], {})[r['star']] = r
    hp_r, ad_r, bad = [], [], []
    for name, d in by.items():
        if 1 in d and 2 in d and d[1]['hp'] > 0 and d[1]['ad'] > 0:
            hp_r.append(d[2]['hp'] / d[1]['hp'])
            ad_r.append(d[2]['ad'] / d[1]['ad'])
        if 2 in d and 3 in d and d[2]['hp'] > 0:
            hp_r.append(d[3]['hp'] / d[2]['hp'])
        if len(d) != 3:
            bad.append((name, sorted(d)))
    return hp_r, ad_r, bad


def main():
    data = fetch()
    heads, rows = parse(data)
    ts = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec='seconds')
    csv_path = os.path.join(OUT, 'tft_unit_stats_set19.csv')
    with open(csv_path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['name', 'cost', 'set', 'star', 'hp', 'dps', 'ad',
                                          'attack_speed', 'armor', 'mr', 'start_mana', 'mana',
                                          'attack_range'])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r['name'], r['star'])))
    m_edit = re.search(r'This page was last edited on ([^<]+)', data.decode('utf-8', 'ignore'))
    last_edited = m_edit.group(1).strip() if m_edit else ''
    hp_r, ad_r, bad = ratio_check(rows)
    import statistics as st
    meta = dict(
        source='community_wiki',
        url=URL,
        license='CC BY-SA 3.0',
        fetched_at=ts,
        raw_sha256=hashlib.sha256(data).hexdigest(),
        raw_bytes=len(data),
        page_last_edited=last_edited,
        rows=len(rows),
        champions=len(set(r['name'] for r in rows)),
        stars=sorted(set(r['star'] for r in rows)),
        hp_ratio_min=round(min(hp_r), 4), hp_ratio_median=round(st.median(hp_r), 4),
        hp_ratio_max=round(max(hp_r), 4),
        ad_ratio_min=round(min(ad_r), 4), ad_ratio_median=round(st.median(ad_r), 4),
        ad_ratio_max=round(max(ad_r), 4),
        champs_not_3_rows=bad[:20],
        note='页面只标 Set，不标 patch；社区维护，需抽样对官方口径。',
    )
    json.dump(meta, open(os.path.join(OUT, 'tft_unit_stats_set19.meta.json'), 'w'),
              ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
