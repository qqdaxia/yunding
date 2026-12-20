"""用 CDragon 快照建装备属性底表，并用 wiki 已解析条目做校验。"""
import csv, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
C = '/workspace/jjc_probe/cdragon_tft.json'
ids = json.load(open(os.path.join(ROOT, 'store/wiki/ddragon_item_ids.json'), encoding='utf-8'))
cn2id = {v: k for k, v in ids.items()}
items = json.load(open(C, encoding='utf-8'))['items']

PCT = {'AD', 'AttackSpeed', 'CritChance', 'Omnivamp', 'Durability', 'DamageAmp', 'LifeSteal'}
FIELDS = ['AD', 'AP', 'Armor', 'MagicResist', 'Health', 'AttackSpeed', 'CritChance', 'Mana', 'StartingMana', 'Omnivamp', 'Durability', 'DamageAmp']


def pick(v):
    base = [x for x in v if str(x.get('apiName', '')).startswith('TFT_Item_')]
    return (base or v)[0]


def main():
    rows = []
    for name, item_id in cn2id.items():
        cand = [x for x in items if x.get('name') == name and x.get('desc')]
        if not cand:
            rows.append({'item_id': item_id, 'name_cn': name, 'source': 'no_cdragon_match'}); continue
        it = pick(cand)
        eff = it.get('effects') or {}
        row = {'item_id': item_id, 'name_cn': name, 'apiName': it.get('apiName'), 'variants': len(cand), 'source': 'cdragon'}
        for f in FIELDS:
            if f in eff:
                v = float(eff[f])
                row[f] = round(v * 100, 2) if f in PCT else round(v, 2)
        row['desc'] = re.sub(r'\s+', ' ', it.get('desc', ''))[:600]
        rows.append(row)
    keys = sorted({k for r in rows for k in r})
    out = os.path.join(ROOT, 'store/wiki/item_stats_base.csv')
    with open(out, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    ok = sum(1 for r in rows if r['source'] == 'cdragon')
    print('rows', len(rows), 'cdragon_match', ok, 'no_match', len(rows) - ok)
    print('with_ad', sum(1 for r in rows if r.get('AD')), 'with_ap', sum(1 for r in rows if r.get('AP')), 'with_passive', sum(1 for r in rows if r.get('desc')))


if __name__ == '__main__':
    main()
