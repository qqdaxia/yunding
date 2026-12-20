"""生成 Set 19 棋子属性页（外部静态表，来源 LoL Wiki）。"""
import csv, json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
S = os.path.join(ROOT, 'store', 'wiki')
P = os.path.join(ROOT, 'reports')


def main():
    rows = list(csv.DictReader(open(os.path.join(S, 'tft_abilities_set19.csv'), encoding='utf-8')))
    meta = json.load(open(os.path.join(S, 'tft_abilities_set19.meta.json'), encoding='utf-8'))
    rows.sort(key=lambda r: (float(r['tier'] or 0), -float(r['hp'] or 0)))
    trs = []
    for r in rows:
        trs.append(
            '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class="num">%s</td></tr>' % (
                r['name'], r['tier'].split('.')[0], r['hp'].split('.')[0], r['ad'].split('.')[0],
                r['armor'].split('.')[0], r['mr'].split('.')[0], r['attack_speed'], r['attack_range'].split('.')[0],
                r['ability'], r['ap_ratios']))
    html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>云顶 Set 19 棋子属性</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;margin:24px;color:#1a1a1a}
h1{font-size:20px}table{border-collapse:collapse;width:100%%;font-size:13px}
th,td{border-bottom:1px solid #e5e5e5;padding:6px 8px;text-align:left}
th{background:#f7f7f7;position:sticky;top:0}td.num{font-variant-numeric:tabular-nums;font-size:11px;color:#555}
.note{background:#fff8e6;border-left:3px solid #e0a800;padding:10px 12px;font-size:13px;margin:12px 0}
code{background:#f2f2f2;padding:1px 4px}</style></head><body>
<h1>云顶 Set 19 棋子基础属性（版本 19.2）</h1>
<div class="note">来源：League of Legends Wiki，许可 CC BY-SA 3.0；抓取时间 %s。社区维护，页面只标 Set 不标 patch；该页最后编辑于 2026-11-28，早于 19.2 上线（12-16），数值需与官方口径抽检。血量与攻击力升星倍率实测均为 1.8。<br>
原始文件 sha256：<code>%s</code></div>
<table><thead><tr><th>棋子</th><th>费用</th><th>血量</th><th>攻击</th><th>护甲</th><th>魔抗</th><th>攻速</th><th>射程</th><th>技能</th><th>系数（按星级）</th></tr></thead>
<tbody>%s</tbody></table></body></html>""" % (meta['fetched_at'], meta['raw_sha256'][:16], '\n'.join(trs))
    os.makedirs(P, exist_ok=True)
    open(os.path.join(P, 'set19-stats.html'), 'w', encoding='utf-8').write(html)
    print('units', len(rows), '-> reports/set19-stats.html')


if __name__ == '__main__':
    main()
