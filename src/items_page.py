"""装备属性总表：114 件有 19.2 页面数值，其余列缺口。"""
import csv, os, html
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))
rows=list(csv.DictReader(open(os.path.join(ROOT,'store/wiki/item_stats_192.csv'),encoding='utf-8')))
import json
_ids=json.load(open(os.path.join(ROOT,'store/wiki/ddragon_item_ids.json'),encoding='utf-8'))
roles={r['name_cn']:r['roles'] for r in csv.DictReader(open(os.path.join(ROOT,'store/wiki/item_roles.csv'),encoding='utf-8'))}
COLS=[('AD','攻击'),('AP','法强'),('AttackSpeed','攻速%'),('CritChance','暴击%'),('Armor','护甲'),('MagicResist','魔抗'),('Health','生命'),('StartingMana','初始法力'),('ManaRegen','回蓝'),('Omnivamp','吸血%'),('Durability','减伤%'),('DamageAmp','增伤%')]
def fmt(v):
    if v in (None,''): return ''
    try:
        x=float(v); return str(int(x)) if x==int(x) else str(x)
    except: return str(v)
def is_emblem(n): return '纹章' in n
eq=[r for r in rows if not is_emblem(r['name_cn'])]
em=[r for r in rows if is_emblem(r['name_cn'])]
_have={r['item_id'] for r in rows}
miss=[{'item_id':k,'name_cn':v} for k,v in _ids.items() if k not in _have]
def group_of(r):
    def f(k):
        try: return float(r.get(k) or 0)
        except: return 0.0
    sc={'法强向':f('AP')+3*f('ManaRegen'),'攻击向':f('AD')+2*f('AttackSpeed')+2*f('CritChance'),
        '防御向':f('Armor')+f('MagicResist')+f('Health')/25,'其他':1}
    return max(sc,key=sc.get)


def table(data):
    th=''.join(f'<th>{h}</th>' for _,h in COLS)
    trs=[]
    for r in sorted(data,key=lambda x:x['name_cn']):
        tds=''.join(f'<td>{fmt(r.get(k))}</td>' for k,_ in COLS)
        role=roles.get(r['name_cn'],'')
        trs.append(f"<tr><td>{html.escape(r['name_cn'])}</td><td>{html.escape(role)}</td>{tds}</tr>")
    return f"<table><tr><th>装备</th><th>角色</th>{th}</tr>{''.join(trs)}</table>"
_un=[r for r in eq if not roles.get(r['name_cn'])]
_grp={}
for r in _un: _grp.setdefault(group_of(r),[]).append(r)
doc=f"""<!doctype html><meta charset="utf-8"><title>云顶 19.2 装备属性总表</title>
<style>body{{font-family:system-ui;max-width:1300px;margin:2rem auto;line-height:1.5}}table{{border-collapse:collapse;width:100%;margin:.5rem 0}}td,th{{border:1px solid #ddd;padding:.25rem .4rem;font-size:.82rem;text-align:right}}td:first-child,td:nth-child(2),th:first-child,th:nth-child(2){{text-align:left}}th{{background:#f6f6f6}}</style>
<h1>云顶 19.2 装备属性总表</h1>
<p>共 {len(rows)} 件：{len(eq)} 件普通装备、{len(em)} 件纹章有 19.2 页面数值；{len(miss)} 件未取得。数值来自 Wiki Module:TFTItemData 的 Current 字段，并套用 19.2 官方补丁说明的两处基础属性改动，空白表示页面未列该项或未取得，不猜。</p>
<h2>普通装备（{len(eq)} 件）</h2>{table(eq)}
<h2>未标角色的装备，按主数值分组</h2><p>只按数值归类，不代表角色判断，请勿当作推荐。</p>{''.join(f"<h3>{g}（{len(v)} 件）</h3>"+table(v) for g,v in _grp.items())}
<h2>纹章（{len(em)} 件）</h2><p>纹章主要提供羁绊，战斗数值较少，单独列出。</p>{table(em)}
<h2>未取得（{len(miss)} 件）</h2><p>{html.escape('、'.join(sorted(r['name_cn'] for r in miss)))}</p>
<p style="color:#666">抓取 2026-12-16；角色列为人工语义标注，未标表示尚未分类。</p>"""
out=os.path.join(ROOT,'reports/items.html'); open(out,'w',encoding='utf-8').write(doc)
print('items',len(eq),'emblems',len(em),'missing',len(miss),'bytes',len(doc.encode()))
