"""用 CDragon 的英文名定位 wiki 页面，批量取全部 170 件装备属性。"""
import csv, json, os, re, subprocess, time
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))
ids=json.load(open(os.path.join(ROOT,'store/wiki/ddragon_item_ids.json'),encoding='utf-8'))
cd=json.load(open('/tmp/cd_latest.json',encoding='utf-8'))['items']
en={i['apiName']:i.get('name') for i in cd if str(i.get('apiName','')).startswith('DA_')}
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0.0.0'
PAIR=re.compile(r'infobox-data-label">([^<]+)</div><div class="infobox-data-value">(.*?)</div>', re.S)
cl=lambda x: re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',x)).strip()
MAP={'Attack damage':'AD','Ability power':'AP','Attack speed':'AttackSpeed','Crit. chance':'CritChance','Armor':'Armor','Magic resist':'MagicResist','Health':'Health','Mana':'Mana','Starting mana':'StartingMana','Mana regeneration':'ManaRegen','Omnivamp':'Omnivamp','Durability':'Durability','Damage Amp':'DamageAmp'}
def num(s):
    m=re.search(r'-?\d+(?:\.\d+)?',s or ''); return float(m.group(0)) if m else None
rows=[]
for iid,cn in ids.items():
    title=en.get(iid)
    row={'item_id':iid,'name_cn':cn,'title':title}
    if not title:
        row['source']='no_en_name'; rows.append(row); continue
    slug=title.replace(' ','_')
    p=subprocess.run(['curl','-s','-L','--http2','-A',UA,f'https://wiki.leagueoflegends.com/en-us/TFT:{slug}'],capture_output=True,text=True)
    pairs={cl(a):cl(b) for a,b in PAIR.findall(p.stdout or '')}
    if not pairs:
        row['source']='no_page'; rows.append(row); continue
    row['source']='wiki'
    for k,f in MAP.items():
        v=num(pairs.get(k))
        if v is not None: row[f]=v
    row['passive']=pairs.get('Passive','')[:300]
    rows.append(row); time.sleep(0.15)
keys=sorted({k for r in rows for k in r})
with open(os.path.join(ROOT,'store/wiki/item_stats_all.csv'),'w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows(rows)
print('items',len(rows),'wiki',sum(1 for r in rows if r['source']=='wiki'),'no_page',sum(1 for r in rows if r['source']=='no_page'),'no_en',sum(1 for r in rows if r['source']=='no_en_name'))
print('with_AD',sum(1 for r in rows if r.get('AD')),'with_AP',sum(1 for r in rows if r.get('AP')),'with_HP',sum(1 for r in rows if r.get('Health')),'with_armor',sum(1 for r in rows if r.get('Armor')))
