"""国服官方阵容详情（32 套）-> store/official/tft_lineup_detail.csv + reports/lineups_detail.html。

来源：game.gtimg.cn 静态 CDN，编辑内容，不是统计数据。
detail 不是严格 JSON（含裸控制字符），必须 json.loads(..., strict=False)。
"""
import csv, html, json, os, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
URL = 'https://game.gtimg.cn/images/lol/act/tftzlkauto/json/lineupJson/s19/6/lineup_detail_total.json'
OUT_CSV = os.path.join(ROOT, 'store', 'official', 'tft_lineup_detail.csv')
OUT_HTML = os.path.join(ROOT, 'reports', 'lineups_detail.html')
FIELDS = ['id', 'line_name', 'quality', 'need_level', 'need_level_early', 'need_level_middle',
          'd_time', 'early_info', 'equipment_info', 'location_info', 'update_time', 'hex_recomm']


def fetch():
    req = urllib.request.Request(URL, headers={'User-Agent': 'Mozilla/5.0'})
    raw = urllib.request.urlopen(req, timeout=30).read()
    data = json.loads(raw.decode('utf-8'))
    items = data if isinstance(data, list) else list(data.values())[0]
    rows = []
    for it in items:
        try:
            det = json.loads(it['detail'], strict=False)
        except Exception:
            continue
        rows.append({
            'id': it.get('id', ''), 'line_name': det.get('line_name', ''),
            'quality': it.get('quality', ''), 'need_level': det.get('needLevel', ''),
            'need_level_early': det.get('needLevel_early', ''), 'need_level_middle': det.get('needLevel_middle', ''),
            'd_time': det.get('d_time', ''), 'early_info': det.get('early_info', ''),
            'equipment_info': det.get('equipment_info', ''), 'location_info': det.get('location_info', ''),
            'update_time': it.get('update_time', ''),
            'hex_recomm': (det.get('hexbuff') or {}).get('recomm', ''),
        })
    return rows


def main():
    rows = fetch()
    with open(OUT_CSV, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader(); [w.writerow(r) for r in rows]

    def short(s, n=180):
        s = (s or '').strip().replace('\n', ' ')
        return html.escape(s[:n] + ('…' if len(s) > n else ''))

    cards = []
    for r in rows:
        cards.append(
            '<div class="card"><h3>%s</h3>'
            '<p class="meta">成型 %s 级 · 前期 %s 级 · 中期 %s 级 · 编辑评级 %s</p>'
            '<p><b>搜牌</b>：%s</p><p><b>装备</b>：%s</p><p><b>站位</b>：%s</p>'
            '<p><b>前期</b>：%s</p></div>'
            % (html.escape(r['line_name']), r['need_level'], r['need_level_early'], r['need_level_middle'],
               html.escape(str(r['quality'])), short(r['d_time'], 140), short(r['equipment_info'], 140),
               short(r['location_info'], 120), short(r['early_info'], 120)))
    doc = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>国服官方阵容详情 · 19.2</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:900px;margin:24px auto;padding:0 16px;line-height:1.7}
.card{border:1px solid #eee;border-radius:8px;padding:12px 16px;margin:12px 0}.card h3{margin:0 0 4px;font-size:15px}
.meta{color:#666;font-size:12px;margin:0 0 8px}p{font-size:13px;margin:4px 0}
.note{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}</style></head><body>
<h1>国服官方阵容详情 · 19.2</h1>
<div class="note">__N__ 套，来源 game.gtimg.cn 静态阵容库（编辑内容，不是统计）。文案为官方作者原文摘要，长句已截断；等级为作者给出的成型/前期/中期节点；编辑评级是官方作者自评，不是统计数据，也不是 T0–T3 强度分级。</div>
__CARDS__
<div class="note">这些是「怎么玩」的编辑建议，与国服聚合榜的「打成什么样」分开看：前者是官方攻略编辑，后者是 19.2 当天排位聚合数据。</div>
</body></html>""".replace('__N__', str(len(rows))).replace('__CARDS__', '\n'.join(cards))
    open(OUT_HTML, 'w', encoding='utf-8').write(doc)
    print('lineups_detail', len(rows), '-> reports/lineups_detail.html')


if __name__ == '__main__':
    main()
