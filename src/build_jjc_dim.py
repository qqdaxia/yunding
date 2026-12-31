#!/usr/bin/env python3
"""从缓存 raw/jjc_19193 重建 JJC 19.19.3 棋子/羁绊/装备三表，并逐字段对拍 store/dim。

只读：不覆盖 dim，重建结果写到 state/jjc_rebuild/。阵容表需要 detail 解析，暂未纳入（D34 剩余）。
"""
import csv
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shop_scope  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'jjc_19193')
DIM = os.path.join(ROOT, 'store', 'dim')
OUT = os.path.join(ROOT, 'state', 'jjc_rebuild')
STATE = os.path.join(ROOT, 'state', 'jjc_field_check.json')
PATCH = '19.19.3'
FETCH = '2026-12-17'


def load(name):
    return json.load(open(os.path.join(RAW, name), encoding='utf-8'))


def rows(name):
    with open(os.path.join(DIM, name), encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def verify_hash():
    man = json.load(open(os.path.join(ROOT, 'state', 'jjc_19193_sources.json'), encoding='utf-8'))
    bad = []
    for f, meta in man['files'].items():
        h = hashlib.sha256(open(os.path.join(RAW, f), 'rb').read()).hexdigest()
        if h != meta['sha256']:
            bad.append(f)
    return bad


def build():
    chess = load('chess_19193.js')['data']
    races = load('race_19193.js')['data']
    jobs = load('job_19193.js')['data']
    equips = load('equip_19193.js')['data']

    by_name = {}
    for r in chess.values():
        if str(r.get('price', '0')) in ('0', ''):
            continue
        by_name.setdefault(r['name'], []).append(r)
    champs = []
    for name, rs in by_name.items():
        one = [r for r in rs if str(r['id']).startswith('1')]
        r = min(one, key=lambda x: int(x['id']))
        def names(mapping, raw):
            out = []
            for x in str(raw or '').split('|'):
                if x and x != '0' and x in mapping:
                    out.append(mapping[x]['name'])
            return out
        tr = names(races, r.get('species')) + names(jobs, r.get('class'))
        champs.append({
            'game': 'jjc', 'chess_id': str(r['id']), 'name': name,
            'cost': r['price'], 'traits': '|'.join(tr),
            'skill_name': r.get('skillName', ''), 'skill_desc': r.get('skillDesc', ''),
            'hp_1star': r['initHP'], 'mp_init': r['initMP'], 'mp_max': r['maxMP'],
            'ad_1star': r['initAttackDamage'], 'attack_speed': r['attackSpeed'],
            'armor': r['armor'], 'magic_resist': r['magicResist'],
            'attack_range': r['attackRange'], 'patch': PATCH,
            'source_url': 'https://game.gtimg.cn/images/lol/act/jkzlk/js/19/19.19.3-S20/chess.js',
            'fetch_date': FETCH, 'status': 'current'})
    champs.sort(key=lambda x: int(x['chess_id']))

    traits = []
    for src, kind, url in [(races, 'race', 'race.js'), (jobs, 'job', 'job.js')]:
        for tid, t in src.items():
            traits.append({'game': 'jjc', 'trait_id': str(tid), 'name': t['name'],
                           'kind': kind, 'breakpoints': t['numList'], 'max_level': t['maxLevel'],
                           'tier_desc': t['desc2'].replace('|', ' / '), 'summary': t['prefix'],
                           'patch': PATCH,
                           'source_url': 'https://game.gtimg.cn/images/lol/act/jkzlk/js/19/19.19.3-S20/' + url,
                           'fetch_date': FETCH})
    traits.sort(key=lambda x: int(x['trait_id']))

    items = []
    for iid, e in equips.items():
        a, b = e.get('synthesis1', '0'), e.get('synthesis2', '0')
        comp = '' if a == '0' or b == '0' else '%s+%s' % (equips[a]['name'], equips[b]['name'])
        items.append({'game': 'jjc', 'equip_id': str(iid), 'name': e['name'],
                      'type': e['type'], 'components': comp, 'effect': e['basicDesc'].strip(),
                      'patch': PATCH,
                      'source_url': 'https://game.gtimg.cn/images/lol/act/jkzlk/js/19/19.19.3-S20/equip.js',
                      'fetch_date': FETCH})
    items.sort(key=lambda x: int(x['equip_id']))
    return champs, traits, items


def compare(prefix, built, dim, fields):
    bad = []
    if len(built) != len(dim):
        bad.append({'count': [len(built), len(dim)]})
    bm = {str(r[fields[0]]): r for r in built}
    dm = {str(r[fields[0]]): r for r in dim}
    if set(bm) != set(dm):
        bad.append({'key_diff': sorted(set(bm) ^ set(dm))[:5]})
    for k in set(bm) & set(dm):
        for f in fields[1:]:
            if str(bm[k][f]).strip() != str(dm[k][f]).strip():
                if len(bad) < 20:
                    bad.append({'id': k, 'field': f, 'built': str(bm[k][f])[:40], 'dim': str(dm[k][f])[:40]})
    return bad


def main():
    os.makedirs(OUT, exist_ok=True)
    bad_hash = verify_hash()
    champs, traits, items = build()
    # D59：94 可购是「在售/商店」口径，必须与被排除的 6 行零交集（fail-closed）
    shop_bad = shop_scope.violations(champs)
    for name, rs in [('champion.csv', champs), ('trait.csv', traits), ('item.csv', items)]:
        with open(os.path.join(OUT, name), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=list(rs[0]))
            w.writeheader()
            w.writerows(rs)
    checks = {
        'sha256_bad': bad_hash,
        'shop_scope': {'rule': shop_scope.RULE_ID, 'row': 'dim_jjc_champion',
                       'built': len(champs), 'excluded_hits': len(shop_bad),
                       'excluded_ids': shop_scope.EXCLUDED_UNIT_IDS},
        'champion': {'built': len(champs), 'dim': 94, 'diff': compare('c', champs, rows('dim_jjc_champion.csv'),
                    ['chess_id', 'name', 'cost', 'traits', 'skill_name', 'skill_desc', 'hp_1star', 'mp_init',
                     'mp_max', 'ad_1star', 'attack_speed', 'armor', 'magic_resist', 'attack_range', 'status'])},
        'trait': {'built': len(traits), 'dim': 49, 'diff': compare('t', traits, rows('dim_jjc_trait.csv'),
                  ['trait_id', 'name', 'kind', 'breakpoints', 'max_level', 'tier_desc', 'summary'])},
        'item': {'built': len(items), 'dim': 172, 'diff': compare('i', items, rows('dim_jjc_item.csv'),
                 ['equip_id', 'name', 'type', 'components', 'effect'])},
        'scope': '棋子/羁绊/装备三表逐字段；阵容表未纳入（D34 剩余）',
    }
    fails = bool(bad_hash) or bool(shop_bad) or any(checks[k]['diff'] for k in ('champion', 'trait', 'item'))
    checks['status'] = 'FAIL' if fails else 'PASS'
    json.dump(checks, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if fails:
        print('JJC_FIELD_CHECK_FAIL', {k: checks[k]['diff'] for k in ('champion', 'trait', 'item') if checks[k]['diff']})
        if shop_bad:
            print('JJC_SHOP_SCOPE_FAIL %s' % [r.get('chess_id') for r in shop_bad])
        return 1
    print('JJC_FIELD_CHECK_PASS 94/49/172 exact fields, sha256 ok, shop scope 0 excluded hit')
    return 0


if __name__ == '__main__':
    sys.exit(main())
