"""把 Wiki Module Current 数值映射到 DA item_id，套用 19.2 官方改动，输出 19.2 装备数值表。"""
import csv, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki')
EN = json.load(open(os.path.join(ROOT, 'raw', 'wiki', 'tft_item_en_16.24.1.json'), encoding='utf-8'))['data']
IDS = json.load(open(os.path.join(W, 'ddragon_item_ids.json'), encoding='utf-8'))
OUT = os.path.join(W, 'item_stats_192.csv')
COLS = ['AD', 'AP', 'Armor', 'AttackSpeed', 'CritChance', 'Health', 'MagicResist',
        'ManaRegen', 'StartingMana', 'DamageAmp', 'Durability', 'Omnivamp']
MAP = {'ad': 'AD', 'ap': 'AP', 'armor': 'Armor', 'as': 'AttackSpeed', 'critchance': 'CritChance',
       'hp': 'Health', 'mr': 'MagicResist', 'manaregen': 'ManaRegen', 'dmg_amp': 'DamageAmp',
       'dmg_red': 'Durability', 'omnivamp': 'Omnivamp'}
# 19.2 官方补丁说明：只有两处非神器基础属性改动；其余为被动文本，不改基础数值
PATCH = {
    "Nashor's Tooth": {'as': 15.0},
    'Steadfast Heart': {'hp': 300.0},
    'Rapid Firecannon': {'dmg_amp': 8.0},
    "Seeker's Armguard": {'armor': 15.0, 'mr': 15.0, 'omnivamp': 25.0},
    # 19.2 未涉、但用光辉版 2× 交叉校验收敛的两条（其余冲突保持并列）
    'Red Buff': {'dmg_amp': 3.0},
    "Striker's Flail": {'dmg_amp': 10.0},
}
CONFLICT = {
    'Crownguard': 'hp',
    'Spirit Visage': 'durability',
    'Spear of Shojin': 'AD/AP',
    'Radiant Spear of Shojin': 'AD/AP',
    'Silvermere Dawn': 'omnivamp',
    'Radiant Warmog\'s Armor': 'hp',
    'Heartsteel Emblem': 'AD/AP',
    'Hitmaker Emblem': 'AD',
    'IllBeats Emblem': 'hp/as',
    'K/DA Emblem': 'hp/ad/ap',
    'Manager Emblem': 'manaregen_label',
}
RESOLVED = {
    'Red Buff': 'radiant_2x',
    "Striker's Flail": 'radiant_2x',
}


def norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower().replace('prismatic', 'radiant'))


def main():
    en2id = {norm(v['name']): k for k, v in EN.items()}
    rows = list(csv.DictReader(open(os.path.join(W, 'item_stats_module.csv'), encoding='utf-8')))
    out, matched, patched = [], 0, 0
    for r in rows:
        iid = en2id.get(norm(r['module_name']))
        if not iid:
            continue
        matched += 1
        row = {'item_id': iid, 'name_cn': IDS.get(iid, ''), 'module_name': r['module_name'],
               'recipe': r.get('recipe', ''), 'source': 'wiki_module_19.2', 'patched': '',
               'conflict': CONFLICT.get(r['module_name'], ''), 'resolution': RESOLVED.get(r['module_name'], '')}
        for k, col in MAP.items():
            if r.get(k) not in (None, ''):
                row[col] = float(r[k])
        if r['module_name'] in PATCH:
            for k, v in PATCH[r['module_name']].items():
                row[MAP[k]] = v
            row['patched'] = '19.2_patch_notes'
            patched += 1
        out.append(row)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['item_id', 'name_cn'] + COLS + ['source', 'module_name', 'recipe', 'patched', 'conflict', 'resolution'])
        w.writeheader(); w.writerows(out)
    cov = sum(1 for r in out if any((r.get(c) or '') != '' for c in COLS))
    print('item_stats_192', len(out), 'with_stat', cov, 'patched', patched, 'matched', matched)


if __name__ == '__main__':
    main()
