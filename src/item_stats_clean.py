"""以 Wiki Module 19.2 数值为主表，输出 item_stats_clean.csv。

旧 CDragon Set18 与旧 Wiki 快照不再参与选值，仅保留在 store/wiki 供对照。
"""
import csv, json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki')
OUT = os.path.join(ROOT, 'store', 'eval', 'item_stats_clean.csv')
COLS = ['AD', 'AP', 'Armor', 'AttackSpeed', 'CritChance', 'Health', 'MagicResist', 'ManaRegen', 'StartingMana', 'DamageAmp', 'Durability', 'Omnivamp']
BOUND = {'AD': 200, 'AP': 200, 'Armor': 200, 'AttackSpeed': 200, 'CritChance': 100, 'Health': 2000,
         'MagicResist': 200, 'ManaRegen': 20, 'StartingMana': 100, 'DamageAmp': 100, 'Durability': 100, 'Omnivamp': 100}


def val(v, col):
    try:
        f = float(str(v).strip())
    except Exception:
        return None
    return f if 0 <= f <= BOUND.get(col, 1e9) else None


def main():
    src = list(csv.DictReader(open(os.path.join(W, 'item_stats_192.csv'), encoding='utf-8')))
    out, covered = [], 0
    for r in src:
        row = {'item_id': r['item_id'], 'name_cn': r.get('name_cn', ''),
               'conflict': r.get('conflict', ''), 'resolution': r.get('resolution', '')}
        has = False
        for c in COLS:
            v = val(r.get(c), c)
            row[c] = '' if v is None else v
            has = has or v is not None
        row['stat_source'] = 'wiki_module_19.2' if has else ''
        covered += has
        out.append(row)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['item_id', 'name_cn'] + COLS + ['stat_source', 'conflict', 'resolution'])
        w.writeheader(); w.writerows(out)
    meta = {'total': len(out), 'covered': covered, 'wiki_module_192': covered, 'cdragon_stale': 0,
            'conflicts': sum(1 for r in out if r['conflict']),
            'source': 'wiki_module Current(19.1 基线) + 19.2 patch notes 4 处基础属性改动'}
    json.dump(meta, open(os.path.join(ROOT, 'store', 'eval', 'item_stats_clean.meta.json'), 'w'), ensure_ascii=False, indent=1)
    print('item_stats_clean', meta)


if __name__ == '__main__':
    main()
