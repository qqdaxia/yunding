"""逐件抓 wiki 装备页（按 CDragon 英文名精确匹配），每件落盘可断点续跑。"""
import csv, json, os, re, subprocess, time
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))
CACHE=os.path.join(ROOT,'store/wiki/item_cache'); os.makedirs(CACHE,exist_ok=True)
ids=json.load(open(os.path.join(ROOT,'store/wiki/ddragon_item_ids.json'),encoding='utf-8'))
cd=json.load(open('/tmp/cd_latest.json',encoding='utf-8'))['items']
en={i['apiName']:i.get('name') for i in cd if str(i.get('apiName','')).startswith('DA_')}
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0.0.0'
PAIR=re.compile(r'infobox-data-label">([^<]+)</div><div class="infobox-data-value">(.*?)</div>', re.S)
cl=lambda x: re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',x)).strip()
MAP={'Attack damage':'AD','Ability power':'AP','Attack speed':'AttackSpeed','Crit. chance':'CritChance','Armor':'Armor','Magic resist':'MagicResist','Health':'Health','Mana':'Mana','Starting mana':'StartingMana','Mana regeneration':'ManaRegen','Omnivamp':'Omnivamp','Durability':'Durability','Damage Amp':'DamageAmp'}
def num(s):
    m=re.search(r'-?\d+(?:\.\d+)?',s or ''); return float(m.group(0)) if m else None
done=0
for iid,cn in ids.items():
    cf=os.path.join(CACHE,iid+'.json')
    if os.path.exists(cf): continue
    title=en.get(iid)
    row={'item_id':iid,'name_cn':cn,'title':title}
    if not title:
        row['source']='no_en_name'; json.dump(row,open(cf,'w')); continue
    p=subprocess.run(['curl','-s','-L','--http2','-A',UA,f"https://wiki.leagueoflegends.com/en-us/TFT:{title.replace(' ','_')}"],capture_output=True,text=True)
    pairs={cl(a):cl(b) for a,b in PAIR.findall(p.stdout or '')}
    if not pairs:
        row['source']='no_page'; json.dump(row,open(cf,'w')); continue
    row['source']='wiki'
    for k,f in MAP.items():
        v=num(pairs.get(k))
        if v is not None: row[f]=v
    row['passive']=pairs.get('Passive','')[:300]
    json.dump(row,open(cf,'w'),ensure_ascii=False); done+=1; time.sleep(0.1)
rows=[json.load(open(os.path.join(CACHE,f),encoding='utf-8')) for f in os.listdir(CACHE) if f.endswith('.json')]
keys=sorted({k for r in rows for k in r})
with open(os.path.join(ROOT,'store/wiki/item_stats_all.csv'),'w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows(rows)
print('rows',len(rows),'new_this_run',done,'wiki',sum(1 for r in rows if r['source']=='wiki'),'no_page',sum(1 for r in rows if r['source']=='no_page'),'no_en',sum(1 for r in rows if r['source']=='no_en_name'))
print('AD',sum(1 for r in rows if r.get('AD')),'AP',sum(1 for r in rows if r.get('AP')),'HP',sum(1 for r in rows if r.get('Health')))
