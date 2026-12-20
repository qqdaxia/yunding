"""生成云顶维表：棋子、羁绊、装备。主键带 tft: 前缀。"""
import csv, json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import guide

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki'); D = os.path.join(ROOT, 'store', 'dim')


TRAIT_ALIAS = {'gufeng': 'heavenscale', 'rock': 'demonvision', 'hyperpop': 'glitterbomb'}
# 同名不同实体：阿卡丽 K/DA 与真实伤害在客户端同名，显示层加括号区分，数值不动
NAME_DISAMBIG = {'akalitruedamage': '阿卡丽（真实伤害）'}

def norm(k):
    return re.sub(r'[^a-z]', '', str(k).lower().replace('da_', ''))


def rows(p):
    return list(csv.DictReader(open(p, encoding='utf-8'))) if os.path.exists(p) else []


def main():
    dd = json.load(open(os.path.join(W, 'ddragon_tft.json'), encoding='utf-8'))
    items = json.load(open(os.path.join(W, 'ddragon_items.json'), encoding='utf-8'))
    lua = guide.load_lua_traits()
    stats = {}
    for r in rows(os.path.join(W, 'tft_unit_stats_set19.csv')):
        if r['star'] == '1':
            stats[norm(r['name'])] = r
    abil = {norm(r['name']): r for r in rows(os.path.join(W, 'tft_abilities_set19.csv'))}
    official = {norm(r['unit_id']): r['unit_id'] for r in rows(os.path.join(ROOT, 'store', 'official', 'tft_hero_rank.csv'))}
    alias = {'akalikda': 'akali', 'nunu': 'nunuwillump', 'seraphineindie': 'seraphine'}
    def lk(d, k):
        return d.get(alias.get(k, k), {})
    out = []
    for k, v in dd['units'].items():
        s = lk(stats, k)
        if not s:
            continue
        a = lk(abil, k); l = lua.get(k, {'origins': [], 'classes': []})
        tcn = [dd['traits'].get(norm(TRAIT_ALIAS.get(norm(t), norm(t))), t) for t in l['origins']]
        ccn = [dd['traits'].get(norm(TRAIT_ALIAS.get(norm(t), norm(t))), t) for t in l['classes'] if t]
        out.append({
            'game': 'tft', 'unit_key': 'tft:u:' + k, 'unit_id': official.get(k, ''),
            'name_cn': NAME_DISAMBIG.get(k, v['name']), 'name_en': s['name'], 'cost': s['cost'],
            'traits': '|'.join(tcn), 'classes': '|'.join(ccn),
            'hp': s['hp'], 'ad': s['ad'], 'attack_speed': s['attack_speed'], 'armor': s['armor'],
            'mr': s['mr'], 'start_mana': s['start_mana'], 'mana': s['mana'], 'attack_range': s['attack_range'],
            'ability': a.get('ability', ''), 'ap_ratios': a.get('ap_ratios', ''),
        })
    out.sort(key=lambda r: (int(float(r['cost'])), r['name_cn']))
    os.makedirs(D, exist_ok=True)
    with open(os.path.join(D, 'dim_tft_champion.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    tc = {}
    for k, v in dd['units'].items():
        if not lk(stats, k):
            continue
        l = lua.get(k, {'origins': [], 'classes': []})
        for t in l['origins'] + [x for x in l['classes'] if x]:
            tc[t] = tc.get(t, 0) + 1
    with open(os.path.join(D, 'dim_tft_trait.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['game', 'trait_key', 'name_cn', 'units'])
        for t, c in sorted(tc.items(), key=lambda x: -x[1]):
            tk = TRAIT_ALIAS.get(norm(t), norm(t))
            w.writerow(['tft', 'tft:t:' + tk, dd['traits'].get(tk, t), c])
    with open(os.path.join(D, 'dim_tft_item.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['game', 'item_key', 'name_cn'])
        for k, n in sorted(items.items(), key=lambda x: x[1]):
            w.writerow(['tft', 'tft:i:' + k, n])
    missing = [k for k in dd['units'] if not lk(stats, k)]
    print('dim champions', len(out), 'traits', len(tc), 'items', len(items), 'missing', missing)


if __name__ == '__main__':
    main()
