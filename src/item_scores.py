"""单件装备结构分 v0（exploratory）。

思路来自 docs/item_model.md：V = DPS^α · EHP^(1-α)，单件分 = exp(ΔlnV)-1。
本脚本只做单件边际，不做三件套组合，也不输出胜率。

已知限制：
- 技能系数无公开乘数，w_A/w_S 只用技能文本的伤害类型近似（89/94 可判）；
- 护甲常数取 100（未官方核对）；
- 不建模施法时间、受击回蓝、唯一被动。
"""
import csv, html, json, math, os, re
import patch_util

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
WIKI = os.path.join(ROOT, 'store', 'wiki')
OUT_CSV = os.path.join(ROOT, 'store', 'eval', 'tft_item_scores.csv')
OUT_HTML = os.path.join(ROOT, 'reports', 'item_scores.html')
K_ARMOR = 100.0  # 护甲/魔抗减免常数，待官方核对


def num(s):
    try:
        return float(str(s).strip())
    except Exception:
        return 0.0


def damage_type(text):
    t = text or ''
    p = bool(re.search(r'physical damage', t, re.I))
    m = bool(re.search(r'magic damage', t, re.I))
    tr = bool(re.search(r'true damage', t, re.I))
    if p and (m or tr):
        return 'mixed'
    if p:
        return 'physical'
    if m or tr:
        return 'magic'
    return 'unknown'


def main():
    champs = list(csv.DictReader(open(os.path.join(ROOT, 'store', 'dim', 'dim_tft_champion.csv'), encoding='utf-8')))
    abil = {r['name']: r for r in csv.DictReader(open(os.path.join(WIKI, 'tft_abilities_set19.csv'), encoding='utf-8'))}
    items = list(csv.DictReader(open(os.path.join(ROOT, 'store', 'eval', 'item_stats_clean.csv'), encoding='utf-8')))
    meta = json.load(open(os.path.join(ROOT, 'store', 'eval', 'item_stats_clean.meta.json'), encoding='utf-8'))
    items = [i for i in items if (i.get('stat_source') or '').startswith('wiki') and not i.get('conflict')]
    og = os.path.join(WIKI, 'opgg_items_192.csv')
    allow = set()
    if os.path.exists(og):
        for r in csv.DictReader(open(og, encoding='utf-8')):
            if r.get('category') in ('core', 'component'):
                allow.add(r['key'])
        items = [i for i in items if i['item_id'] in allow]
    BAN = ('光明版', '神器', '纹章', '金铲铲', '锅锅', '复制器', '重铸器', '拆卸器')
    BAN_ID = ('_Artifact_', '_Radiant', '_Emblem', '_Support_')
    items = [i for i in items if i.get('item_id') and (i.get('name_cn') or '').strip()
             and not any(b in i['name_cn'] for b in BAN)
             and not any(b in i['item_id'] for b in BAN_ID)]

    W = {'physical': (0.90, 0.10), 'magic': (0.05, 1.00), 'mixed': (0.60, 0.60), 'unknown': (0.50, 0.50)}
    conf = meta.get('conflicts', 0)
    cov = sum(1 for i in items if any((i.get(k) or '').strip() for k in ('AD','AP','Armor','AttackSpeed','CritChance','Health','MagicResist','ManaRegen','StartingMana')))
    rows = []
    for c in champs:
        hp, ad, as_, ar, mr = num(c['hp']), num(c['ad']), num(c['attack_speed']), num(c['armor']), num(c['mr'])
        if hp <= 0 or ad <= 0:
            continue
        a = abil.get(c.get('name_en', '')) or abil.get(c.get('name_cn', '')) or {}
        dtype = damage_type((a.get('active') or '') + ' ' + (a.get('passive') or ''))
        wa, ws = W[dtype]
        tank = ('护卫' in (c.get('classes') or '')) or ('主宰' in (c.get('classes') or '')) or (hp >= 1100 and ad <= 60)
        alpha = 0.15 if tank else 0.85
        scored = []
        for it in items:
            d_ad, d_ap = num(it.get('AD')), num(it.get('AP'))
            d_as, d_crit = num(it.get('AttackSpeed')), num(it.get('CritChance'))
            d_hp, d_ar, d_mr = num(it.get('Health')), num(it.get('Armor')), num(it.get('MagicResist'))
            d_mr2 = num(it.get('ManaRegen'))
            if not any([d_ad, d_ap, d_as, d_crit, d_hp, d_ar, d_mr, d_mr2]):
                continue
            dln_dps = (wa * math.log(1 + d_ad / ad) if d_ad else 0) \
                + (wa * 0.8 * math.log(1 + d_as / 100.0) if d_as else 0) \
                + ((wa * 0.0025 * d_crit) if dtype != 'magic' else 0) \
                + (ws * math.log(1 + d_ap / 100.0) if d_ap else 0) \
                + (ws * 0.25 * math.log(1 + d_mr2 / 5.0) if d_mr2 else 0)
            dln_ehp = (math.log(1 + d_hp / hp) if d_hp else 0) \
                + ((ar / (K_ARMOR + ar)) * math.log(1 + d_ar / ar) if d_ar and ar else 0) \
                + ((mr / (K_ARMOR + mr)) * math.log(1 + d_mr / mr) if d_mr and mr else 0)
            score = 100 * (math.exp(alpha * dln_dps + (1 - alpha) * dln_ehp) - 1)
            scored.append((score, it['name_cn'], it['item_id']))
        scored.sort(reverse=True)
        rows.append({'unit_id': c['unit_id'], 'name': c['name_cn'], 'cost': c['cost'],
                     'damage_type': dtype, 'alpha': alpha,
                     'top1': scored[0][1] if scored else '', 'top1_score': round(scored[0][0], 2) if scored else '',
                     'top2': scored[1][1] if len(scored) > 1 else '', 'top2_score': round(scored[1][0], 2) if len(scored) > 1 else '',
                     'top3': scored[2][1] if len(scored) > 2 else '', 'top3_score': round(scored[2][0], 2) if len(scored) > 2 else ''})

    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with open(OUT_CSV, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); [w.writerow(r) for r in rows]

    cards = '\n'.join(
        '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
        % (html.escape(r['name']), r['cost'], {'physical': '物理', 'magic': '魔法', 'mixed': '混合', 'unknown': '未知'}[r['damage_type']],
           html.escape(r['top1']), html.escape(r['top2']), html.escape(r['top3'])) for r in rows)
    ver = patch_util.current_patch() or '?'
    doc = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>单件装备结构分 · __VER__</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:900px;margin:24px auto;padding:0 16px;line-height:1.7}
table{border-collapse:collapse;width:100%%;font-size:13px}th,td{border-bottom:1px solid #eee;padding:6px;text-align:left}
.note{background:#fff4e5;border-left:3px solid #e08a00;padding:10px 14px;font-size:13px;color:#555}</style></head><body>
<h1>单件装备结构分 · __VER__（暂停发布）</h1>
<div class="note"><b>这不是胜率，也不是推荐</b>。分数来自属性边际模型（V = DPS^α·EHP^(1-α)），只说明「这件装备对这个棋子的属性提升幅度」。技能系数无公开乘数，伤害类型按技能文本判定，护甲常数取 100 未官方核对，唯一被动与施法时间未建模。三件套组合更复杂，本表不涉及。</div>
<table><thead><tr><th>棋子</th><th>费用</th><th>伤害类型</th><th>第一件</th><th>第二件</th><th>第三件</th></tr></thead><tbody>
__ROWS__
</tbody></table>
<div class="note">数值覆盖：__COV__/__ALL__ 件装备有可解析属性（已剔除光明版/神器/纹章与离群值）。数值来自 Wiki Module:TFTItemData 的 Current 字段，并套用 __VER__ 官方补丁说明的四处基础属性改动（纳什之牙攻速、坚定之心生命、疾射火炮伤害增幅、探索者护臂护甲/魔抗/吸血）。CDragon 最高 Set18，已整级弃用、不参与打分。
<b>已知系统性偏差</b>：模型没有装备格机会成本，全属性装备（如三相之力）会被系统性高估；技能系数缺失，AD/AP 通道权重只是近似。因此排名只能用来排查明显不合理，<b>不能当出装推荐</b>。用途：排查明显不合理的目标（例如法系主 C 排在第一位的是纯攻击装），不是给玩家抄作业。</div>
</body></html>""".replace('__ROWS__', cards).replace('__VER__', ver).replace('__COV__', str(cov)).replace('__ALL__', str(len(items))).replace('__CONF__', str(conf)).replace('__STALE__', str(meta.get('cdragon_stale', 0)))
    open(OUT_HTML, 'w', encoding='utf-8').write(doc)
    print('item_scores', len(rows), 'champions -> reports/item_scores.html')


if __name__ == '__main__':
    main()
