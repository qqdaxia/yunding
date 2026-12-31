"""偏差登记页：把 state/deviations.json 渲染成 reports/deviations.html。"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official
import patch_util

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
VER = patch_util.current_patch() or '?'
D = json.load(open(os.path.join(ROOT, 'state', 'deviations.json'), encoding='utf-8'))
items = D['items']
COLOR = {'已修': '#1e6b3a', '观察中': '#8a5200', '限制': '#8a1c14'}
cnt = {}
for it in items:
    cnt[it['status']] = cnt.get(it['status'], 0) + 1
rows = ''.join(
    '<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td><td style="color:%s"><b>%s</b></td></tr>'
    % (it['id'], it['scope'], it['title'], it['evidence'], COLOR.get(it['status'], '#333'), it['status'])
    for it in items)
g = official.gate()
live = ''.join('<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%s</td><td>%s</td></tr>' % (
    k, v['rows'], v['avg_out_of_range'], v['count_inconsistent'],
    str(v['min_avg']), str(v['max_avg'])) for k, v in g.items() if k != 'total')
fixes = ''.join('<li><b>%s</b> %s</li>' % (it['id'], it['fix']) for it in items)
html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>偏差登记</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:1000px;margin:24px auto;line-height:1.7;padding:0 16px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #eee;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#fafafa}.note{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}</style></head><body>
<h1>偏差登记 · __DATE__</h1>
<div class="note">适用版本 __VER__ · 数据日期 __DATE__。登记的是本项目已发现的口径偏差与发布偏差，每条给证据与修正。已修 __FIXED__ 条，观察中 __WATCH__ 条，限制 __LIMIT__ 条。<br>
原则：字段超出物理上限的，不当数据用；不可校验的，不展示；样本不够的，标成 exploratory。</div>
<table><tr><th>编号</th><th>范围</th><th>偏差</th><th>证据</th><th>状态</th></tr>__ROWS__</table>
<h2>当前实测（每次生成时刷新）</h2>
<div class="note">六张国服榜的即时校验结果；total 当前为 __TOTAL__。窗口按自然日滚动，数值会变，以本表为准。</div>
<table><tr><th>表</th><th>行数</th><th>名次越界</th><th>计数不自洽</th><th>avg 最小</th><th>avg 最大</th></tr>__LIVE__</table>
<h2>对应修正</h2><ul>__FIXES__</ul>
<div class="note">复查方式：<code>python3 src/official.py</code> 会打印六张国服榜的越界与计数不自洽行数；<code>python3 src/official_gate.py</code> 落 _gate.json 供审计读取。</div>
</body></html>""".replace('__DATE__', D['updated_at']).replace('__VER__', VER).replace('__ROWS__', rows).replace('__FIXES__', fixes).replace(
    '__FIXED__', str(cnt.get('已修', 0))).replace('__LIVE__', live).replace(
    '__TOTAL__', '{:,}'.format(int(g['total'] or 0))).replace('__WATCH__', str(cnt.get('观察中', 0))).replace('__LIMIT__', str(cnt.get('限制', 0)))
open(os.path.join(ROOT, 'reports', 'deviations.html'), 'w', encoding='utf-8').write(html)
print('deviations', len(items), 'items -> reports/deviations.html')
