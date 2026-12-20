"""按 wiki 页面批量补装备属性：只收能定位页面且解析出数值的件。"""
import csv, json, os, re, subprocess, time
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))
pages=json.load(open(os.path.join(ROOT,'store/wiki/item_pages.json')))
ids=json.load(open(os.path.join(ROOT,'store/wiki/ddragon_item_ids.json')))
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0.0.0'
PAIR=re.compile(r'infobox-data-label">([^<]+)</div><div class="infobox-data-value">(.*?)</div>', re.S)
cl=lambda x: re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',x)).strip()
def n(s):
    s=s.lower().replace('da_','').replace('artifact_','').replace('radiant','')
    return re.sub(r'[^a-z]','',re.sub(r'19','',s))
pm={n(v):v for v in pages.values()}
MAP={'Attack damage':'AD','Ability power':'AP','Attack speed':'AttackSpeed','Crit. chance':'CritChance','Armor':'Armor','Magic resist':'MagicResist','Health':'Health','Mana':'Mana','Starting mana':'StartingMana','Mana regeneration':'ManaRegen','Omnivamp':'Omnivamp','Durability':'Durability','Damage Amp':'DamageAmp'}
def num(s):
    m=re.search(r'-?\d+(?:\.\d+)?',s or ''); return float(m.group(0)) if m else None
rows=[]; ok=0; fail=0
for i,(iid,cn) in enumerate(ids.items()):
    slug=pm.get(n(iid))
    if not slug: rows.append({'item_id':iid,'name_cn':cn,'source':'no_page'}); continue
    p=subprocess.run(['curl','-s','--http2','-A',UA,f'https://wiki.leagueoflegends.com/en-us/TFT:{slug}'],capture_output=True,text=True)
    if not p.stdout: fail+=1; rows.append({'item_id':iid,'name_cn':cn,'slug':slug,'source':'empty'}); continue
    pairs={cl(a):cl(b) for a,b in PAIR.findall(p.stdout)}
    row={'item_id':iid,'name_cn':cn,'slug':slug,'source':'wiki'}
    for k,f in MAP.items():
        v=num(pairs.get(k))
        if v is not None: row[f]=v
    row['passive']=pairs.get('Passive','')[:400]
    rows.append(row); ok+=1
    time.sleep(0.15)
keys=sorted({k for r in rows for k in r})
with open(os.path.join(ROOT,'store/wiki/item_stats_wiki_all.csv'),'w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows(rows)
print('total',len(rows),'fetched',ok,'fail',fail,'no_page',len(rows)-ok-fail)
print('with_AD',sum(1 for r in rows if r.get('AD')),'with_AP',sum(1 for r in rows if r.get('AP')),'with_HP',sum(1 for r in rows if r.get('Health')))
