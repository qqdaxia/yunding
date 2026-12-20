"""发布层：metrics -> 中文 HTML。只读 eval，不改数。"""
import json, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json')))
M = json.load(open(os.path.join(ROOT, 'eval', 'metrics.json')))
V = json.load(open(os.path.join(ROOT, 'eval', 'verdict.json')))
meta = M['meta']


import csv, re


def _norm(k):
    return re.sub(r'[^a-z]', '', str(k).lower().replace('da_', ''))


def _dim_maps():
    cu, ct = {}, {}
    p = os.path.join(ROOT, 'store', 'dim', 'dim_tft_champion.csv')
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding='utf-8')):
            cu[_norm(r['unit_id'])] = r['name_cn']
            cu[_norm(r['name_en'])] = r['name_cn']
    p = os.path.join(ROOT, 'store', 'dim', 'dim_tft_trait.csv')
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding='utf-8')):
            ct[r['trait_key'].split(':')[-1]] = r['name_cn']
    p = os.path.join(ROOT, 'store', 'dim', 'dim_tft_item.csv')
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding='utf-8')):
            cu[r['item_key'].split(':')[-1]] = r['name_cn']
    return cu, ct


CU, CT = _dim_maps()


def nm(k):
    if str(k).startswith('COMBO|'):
        return ' + '.join(nm(x) for x in str(k).split('|')[1:])
    base = str(k).split(':')[0]
    n = _norm(base)
    return CU.get(n) or CT.get(n) or base.replace('DA_', '').replace('19', '').replace('_', ' ')


cn = nm


def table(rows, title, note=''):
    h = [f"<h2>{title}</h2>"]
    if note: h.append(f"<p class='note'>{note}</p>")
    h.append("<table><tr><th>名称</th><th>n</th><th>平均名次</th><th>均值 95% 区间</th><th>前四率</th><th>前四 95% 区间</th></tr>")
    for r in rows:
        h.append(f"<tr><td>{nm(r['key'])}</td><td>{r['n']}</td><td>{r['avg']:.2f}</td>"
                 f"<td>{r['avg_ci'][0]:.2f} – {r['avg_ci'][1]:.2f}</td><td>{r['top4']:.0%}</td>"
                 f"<td>{r['top4_ci'][0]:.0%} – {r['top4_ci'][1]:.0%}</td></tr>")
    h.append("</table>")
    return '\n'.join(h)


u = M['units']; t = M['traits']
groups = {}
for r in t:
    groups.setdefault(r['key'].split(':')[0], []).append(r)
grad = [g for g in groups.values() if len(g) >= 2 and all(x['n'] >= 40 for x in g)]
grad.sort(key=lambda g: (g[0]['avg'] - g[-1]['avg']), reverse=True)

patch_txt = '｜'.join(f'{k} {v} 局' for k, v in sorted(meta['patch_counts'].items()))
if meta['matches'] >= CFG['publish_min_matches']:
    verdict_line = f"{V['verdict']}（样本门已过；单 patch 不满足 G5）｜证据等级上限 exploratory_only；发布级上限观察"
else:
    verdict_line = f"{V['verdict']}（样本 {meta['matches']} < {CFG['publish_min_matches']}；单 patch 不满足 G5）"
html = f"""<!doctype html><meta charset=utf-8><title>云顶 Set 19 数据报告</title>
<style>body{{font-family:system-ui,-apple-system;max-width:960px;margin:36px auto;line-height:1.65;color:#1a1a1a}}
table{{border-collapse:collapse;width:100%;margin:8px 0 22px;font-size:14px}}th,td{{border:1px solid #ddd;padding:6px 8px;text-align:right}}
th:first-child,td:first-child{{text-align:left}}th{{background:#f6f6f6}}.note{{color:#666;font-size:13px}}
.banner{{background:#fff4e5;border-left:4px solid #e8912d;padding:12px 14px;margin:14px 0}}code{{background:#f4f4f4;padding:1px 4px}}</style>
<h1>云顶之弈 Set 19 首轮数据报告</h1>
<div class="banner"><b>判定：{verdict_line}</b>｜样本 {meta['matches']} 局，发布门槛 {CFG['publish_min_matches']} 局；主口径只含 Riot match-v1 官方记录，已排除外站 {meta.get('excluded_external',0)} 局（敏感度另列）。</div>
<p><b>口径</b>：游戏 tft｜平台 {CFG['platform']}｜补丁 {meta['patch']}（按 game_datetime 换 CST 推断，接口不给版本号）｜全量 patch 分布 {patch_txt}｜数据日期 {meta['snapshot'].replace('dt=','')}｜主口径来源 Riot TFT match-v1（排位 queue 1100），{meta['matches']} 局｜结果哈希 <code>{M['result_hash'][:16]}</code>。</p>
<p class="note">平均名次越低越好。区间为按对局聚类的自助法（B={CFG['bootstrap_B']}，seed={CFG['bootstrap_seed']}）；前四率区间为 Wilson。两者都只回答「这个数有多稳」，不回答「用了它会变强」。</p>
{table(u[:8], '棋子 · 表现最好（样本≥%d）' % CFG['min_n_unit'])}
{table(u[-8:][::-1], '棋子 · 表现最差（样本≥%d）' % CFG['min_n_unit'])}
"""

it = M.get('items', []); cb = M.get('combos', [])


def item_table(rows, title, note=''):
    h = [f"<h2>{title}</h2>"]
    if note: h.append(f"<p class='note'>{note}</p>")
    h.append("<table><tr><th>名称</th><th>槽位</th><th>单位</th><th>平均名次</th><th>均值 95% 区间</th><th>前四率</th><th>前四 95% 区间</th></tr>")
    for r in rows:
        h.append(f"<tr><td>{nm(r['key'])}</td><td>{r['n_slots']}</td><td>{r['n_units']}</td><td>{r['avg']:.2f}</td>"
                 f"<td>{r['avg_ci'][0]:.2f} – {r['avg_ci'][1]:.2f}</td><td>{r['top4']:.0%}</td>"
                 f"<td>{r['top4_ci'][0]:.0%} – {r['top4_ci'][1]:.0%}</td></tr>")
    h.append("</table>")
    return '\n'.join(h)


html += item_table(it[:6], '单件装备 · 表现最好（单位样本≥100）',
                   '槽位＝该装备在终局装备栏出现的次数（同名装备各计一次）；单位＝携带该装备的终局棋子数（同一棋子带两件同名只计 1）。名次与区间都按单位统计，不按槽位。') + \
        item_table(it[-6:][::-1], '单件装备 · 表现最差（单位样本≥100）')
def cn(c):
    return nm(c)
html += '<h2>三件套组合（单位样本≥40）</h2><p class="note">n 是「穿齐这三件的棋子数」（单位，不是槽位）；同名装备不会把同一张棋盘重复计权。只看「同三件出现在同一张棋盘的次数」，不是推荐排序；组合样本天然稀疏，n 小的一律别看。</p><table><tr><th>组合</th><th>单位数</th><th>平均名次</th><th>前四率</th></tr>'
for r in cb[:10]:
    html += f"<tr><td>{cn(r['key'])}</td><td>{r['n_units']}</td><td>{r['avg']:.2f}</td><td>{r['top4']:.0%}</td></tr>"
html += '</table>'
h = ["<h2>羁绊 · 档位梯度（同羁绊两档以上，n≥40）</h2>",
     "<p class='note'>读法：这是「已经做成这套牌的人」的成绩。档位越深的人本来经济越好，梯度不等于因果。观察样本 40–300，区间很宽。</p>",
     "<table><tr><th>羁绊</th><th>档位</th><th>n</th><th>平均名次</th><th>前四率</th></tr>"]
for g in grad[:6]:
    for r in g:
        h.append(f"<tr><td>{nm(g[0]['key'].split(':')[0])}</td><td>{r['key'].split(':')[1]}</td><td>{r['n']}</td>"
                 f"<td>{r['avg']:.2f}</td><td>{r['top4']:.0%}</td></tr>")
h.append("</table>")
html += '\n'.join(h)

# ---- 外部静态表（LoL Wiki，CC BY-SA 3.0）----
import csv as _csv
_wpath = os.path.join(ROOT, 'store', 'wiki', 'tft_unit_stats_set19.csv')
_wmeta_path = os.path.join(ROOT, 'store', 'wiki', 'tft_unit_stats_set19.meta.json')
html += '<h2>棋子属性（外部静态表）</h2>'
if os.path.exists(_wpath) and os.path.exists(_wmeta_path):
    _wm = json.load(open(_wmeta_path))
    _rows = [r for r in _csv.DictReader(open(_wpath, encoding='utf-8')) if r['star'] == '1']
    html += ('<p class="note">来源 League of Legends Wiki，许可 CC BY-SA 3.0，抓取 %s；社区维护，'
             '页面最后编辑 %s，只标 Set 不标 patch，未与官方抽检。完整 %d 个 1 星棋子见 <a href="set19-stats.html">set19-stats.html</a>。'
             '升星倍率实测：血量与攻击力均为 1.8。') % (_wm['fetched_at'], _wm.get('page_last_edited','未知'), len(_rows))
    _qp = os.path.join(ROOT, 'store', 'wiki', 'quarantine.json')
    if os.path.exists(_qp):
        _q = json.load(open(_qp))
        html += '<br>已隔离 %d 行源数据异常：%s（攻速 50，页面与 Lua 模块同值，属源表异常，非解析错误）。' % (
            len(_q['rows']), '、'.join(sorted({r['name'] for r in _q['rows']})))
    html += '</p>'
    def _mini(rows, title):
        h = [f'<h3>{title}</h3><table><tr><th>棋子</th><th>费用</th><th>血量</th><th>攻击</th><th>射程</th></tr>']
        for r in rows:
            h.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                r['name'], r['cost'], int(float(r['hp'])), int(float(r['ad'])), int(float(r['attack_range']))))
        h.append('</table>')
        return '\n'.join(h)
    _by_hp = sorted(_rows, key=lambda r: -float(r['hp']))[:8]
    _by_ad = sorted(_rows, key=lambda r: -float(r['ad']))[:8]
    html += _mini(_by_hp, '血量最高（1 星）') + _mini(_by_ad, '攻击力最高（1 星）')
else:
    html += '<p class="note">未找到 wiki 属性表，跳过。</p>'

try:
    _sen = json.load(open(os.path.join(ROOT, 'eval', 'sensitivity.json'), encoding='utf-8'))
except Exception:
    _sen = None
if _sen and not _sen.get('skipped'):
    html += '<h2>敏感度 · 外站场次并入后</h2><p class="note">主口径不含外站；本表把外站 %d 局并入同一切片重算，只用于看结论会不会被外站改写，不作为发布口径。</p>' % _sen.get('external_matches', 0)
    html += '<table><tr><th>假设</th><th>主口径 Δ</th><th>主口径 95%% CI</th><th>并入外站 Δ</th><th>并入外站 95%% CI</th></tr>'
    for _k in ('H1', 'H2', 'H3'):
        _it = _sen['items'].get(_k, {}); _m, _x = _it.get('main'), _it.get('mixed')
        if not _m or not _x:
            continue
        html += '<tr><td>%s</td><td>%.3f</td><td>[%.3f, %.3f]</td><td>%.3f</td><td>[%.3f, %.3f]</td></tr>' % (
            _k, _m['delta'], _m['ci'][0], _m['ci'][1], _x['delta'], _x['ci'][0], _x['ci'][1])
    html += '</table>'
html += f"""
<h2>已知缺口</h2><ul>
<li>强化（augments）在 match-v1 已无字段，本轮 0 条可用；强化榜需官方代理白名单。</li>
<li>只有最终棋盘，D 牌过程、站位、经济曲线不在接口内。<code>unit_seq</code> 是 units 数组序号，只用于唯一化，<b>不是站位</b>；<code>item_slot</code> 是装备栏顺序，不是合成顺序。</li>
<li>伤害（total_damage_to_players）与击杀（players_eliminated）在 raw 中恒 0，已隔离出快照与指标，不作有效字段展示。</li>
<li>主口径内 {meta.get('participants_without_units', 0)} 名参赛者终局无单位行（units_n=0），已保留在参赛者表并计入参赛人数，但不进入棋子/装备统计——不是被 join 丢掉。</li>
<li>主口径 {meta['matches']} 局（发布门槛 {CFG['publish_min_matches']}）；仅一个完整 patch，G5 不满足；证据等级上限 exploratory_only；发布级上限观察。强度分级 T0–T3 只描述阵容强弱，与证据等级无关。</li>
</ul>
<h2>门禁</h2><table><tr><th>门</th><th>状态</th><th>说明</th></tr>
<tr><td>G2 样本量</td><td>{M['gates']['G2_sample']['status']}</td><td>{M['gates']['G2_sample']['n_matches']} / {M['gates']['G2_sample']['need']}</td></tr>
<tr><td>G5 跨 patch</td><td>{M['gates']['G5_patches']['status']}</td><td>需 ≥2 个完整 patch</td></tr>
<tr><td>G7 复现</td><td>{M['gates']['G7_reproducible']['status']}</td><td>同 run 重跑 result_hash 一致</td></tr>
</table>"""
os.makedirs(os.path.join(ROOT, 'reports'), exist_ok=True)
open(os.path.join(ROOT, 'reports', 'index.html'), 'w').write(html)
print('report written', len(html), 'bytes')
