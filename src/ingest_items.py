"""解析 wiki 单件装备页的 infobox，生成装备属性表。LIMIT 控制试跑数量。"""
import csv, json, os, re, sys, time
import httpx

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki'); OUT = os.path.join(W, 'tft_item_stats.csv')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
LIMIT = int(os.environ.get('LIMIT', '0'))
PAIR = re.compile(r'infobox-data-label">([^<]+)</div><div class="infobox-data-value">(.*?)</div>', re.S)


def clean(s):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', s)).strip()


def main():
    items = json.load(open(os.path.join(W, 'ddragon_items.json'), encoding='utf-8'))
    ids = json.load(open(os.path.join(W, 'ddragon_item_ids.json'), encoding='utf-8'))
    pages = json.load(open(os.path.join(W, 'item_pages.json'), encoding='utf-8'))
    norm = lambda x: re.sub(r'(19)?$', '', re.sub(r'[^a-z0-9]', '', x.lower()))
    rows, errors = [], 0
    todo = list(ids.items())
    if LIMIT:
        todo = todo[:LIMIT]
    with httpx.Client(http2=True, headers={'User-Agent': UA}, timeout=30, follow_redirects=True) as c:
        for i, (item_id, name_cn) in enumerate(todo):
            en = pages.get(norm(item_id[3:] if item_id.startswith('DA_') else item_id))
            if not en:
                errors += 1; rows.append({'item_id': item_id, 'name_cn': name_cn, 'http': 'NO_PAGE'}); continue
            url = 'https://wiki.leagueoflegends.com/en-us/TFT:' + en
            try:
                r = c.get(url)
                if r.status_code != 200:
                    errors += 1; rows.append({'item_id': item_id, 'name_cn': name_cn, 'http': r.status_code}); continue
                pairs = dict((clean(a), clean(b)) for a, b in PAIR.findall(r.text))
                rows.append({'item_id': item_id, 'name_cn': name_cn, 'http': 200, **pairs})
            except Exception as e:
                errors += 1; rows.append({'item_id': item_id, 'name_cn': name_cn, 'http': 'ERR ' + str(e)[:40]})
            time.sleep(0.3)
            if i % 20 == 0:
                print('done', i, flush=True)
    keys = sorted({k for r in rows for k in r})
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    print('items', len(rows), 'errors', errors, 'fields', keys)


if __name__ == '__main__':
    main()
