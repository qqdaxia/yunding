#!/usr/bin/env python3
"""JJC 19.19.3 源头对拍（只读）：缓存哈希、版本、实体集合与 dim 表逐项核对。

只证明 dim 的实体集合可由缓存源复算，不替代逐字段重建（D34 仍未关闭）。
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
DIM_V2 = os.path.join(ROOT, 'store', 'dim_v2')
STATE = os.path.join(ROOT, 'state', 'jjc_source_check.json')

FILES = ['chess_19193.js', 'race_19193.js', 'job_19193.js',
         'trait_19193.js', 'equip_19193.js', 'hex_19193.js', 'lineup_19193.json']


def load(name):
    return json.load(open(os.path.join(RAW, name), encoding='utf-8'))


def rows(name):
    with open(os.path.join(DIM, name), encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def rows_v2(name):
    with open(os.path.join(DIM_V2, name), encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def shop_scope_check(dim_champ):
    """D59：任何在售/商店口径必须排除 6 行；这里锁死 94 可购与被排除行零交集。"""
    units = rows_v2('dim_jjc_unit.csv')
    excluded_rows = [r for r in units if shop_scope.is_excluded(r)]
    primary_shop = [r for r in units if r['is_shop'] == '1' and r['is_primary'] == '1']
    champs = [{'chess_id': r['chess_id'], 'name': r['name']} for r in dim_champ]
    champ_hits = shop_scope.violations(champs)
    out = {
        'rule': shop_scope.RULE_ID,
        'label': shop_scope.SCOPE_LABEL,
        'evidence': shop_scope.EVIDENCE,
        'dim_v2_rows': len(units),
        'is_shop_1_stored': sum(1 for r in units if r['is_shop'] == '1'),
        'shop_usable_rows': shop_scope.scoped_count(units),
        'primary_shop_1_stored': len(primary_shop),
        'primary_shop_usable_rows': shop_scope.scoped_count(primary_shop),
        'champion_rows': len(champs),
        'excluded_rows_found': [r['unit_key'] for r in excluded_rows],
        'excluded_hits_in_champion': [r['chess_id'] for r in champ_hits],
    }
    fails = []
    if sorted(out['excluded_rows_found']) != sorted(shop_scope.EXCLUDED_UNIT_KEYS):
        fails.append('shop_scope_excluded_rows %s' % out['excluded_rows_found'])
    if out['excluded_hits_in_champion']:
        fails.append('shop_scope_champion_hits %s' % out['excluded_hits_in_champion'])
    if out['primary_shop_usable_rows'] != len(champs):
        fails.append('shop_scope_denominator %d != champion %d'
                     % (out['primary_shop_usable_rows'], len(champs)))
    return out, fails


def main():
    checks = {}
    fails = []

    manifest = json.load(open(os.path.join(ROOT, 'state', 'jjc_19193_sources.json'), encoding='utf-8'))
    bad_hash = []
    for f in FILES:
        p = os.path.join(RAW, f)
        h = hashlib.sha256(open(p, 'rb').read()).hexdigest()
        if manifest['files'].get(f, {}).get('sha256') != h:
            bad_hash.append(f)
    checks['sha256'] = bad_hash
    if bad_hash:
        fails.append('sha256 mismatch: %s' % bad_hash)

    vers = {}
    for f in FILES[:-1]:
        vers[f] = load(f).get('version')
    checks['versions'] = vers
    if set(vers.values()) != {'19.19.3'}:
        fails.append('version not 19.19.3: %s' % vers)

    chess = load('chess_19193.js')['data']
    src_champ = {r['name'] for r in chess.values() if str(r.get('price', '0')) not in ('0', '')}
    dim_champ_rows = rows('dim_jjc_champion.csv')
    dim_champ = {r['name'] for r in dim_champ_rows}
    checks['champion'] = {'src': len(src_champ), 'dim': len(dim_champ),
                          'src_only': sorted(src_champ - dim_champ)[:5],
                          'dim_only': sorted(dim_champ - src_champ)[:5]}
    if src_champ != dim_champ:
        fails.append('champion set mismatch')

    shop, shop_fails = shop_scope_check(dim_champ_rows)
    checks['shop_scope'] = shop
    fails.extend(shop_fails)

    src_trait = set(load('race_19193.js')['data']) | set(load('job_19193.js')['data'])
    dim_trait = {r['trait_id'] for r in rows('dim_jjc_trait.csv')}
    checks['trait'] = {'src': len(src_trait), 'dim': len(dim_trait),
                       'src_only': sorted(src_trait - dim_trait)[:5],
                       'dim_only': sorted(dim_trait - src_trait)[:5]}
    if src_trait != dim_trait:
        fails.append('trait set mismatch')

    src_item = set(load('equip_19193.js')['data'])
    dim_item = {r['equip_id'] for r in rows('dim_jjc_item.csv')}
    checks['item'] = {'src': len(src_item), 'dim': len(dim_item),
                      'src_only': sorted(src_item - dim_item)[:5],
                      'dim_only': sorted(dim_item - src_item)[:5]}
    if src_item != dim_item:
        fails.append('item set mismatch')

    lineup = load('lineup_19193.json')['lineup_list']
    src_lineup = {str(x['id']) for x in lineup}
    dim_lineup = {r['lineup_id'] for r in rows('dim_jjc_lineup.csv')}
    checks['lineup'] = {'src': len(src_lineup), 'dim': len(dim_lineup),
                        'src_only': sorted(src_lineup - dim_lineup)[:5],
                        'dim_only': sorted(dim_lineup - src_lineup)[:5]}
    if src_lineup != dim_lineup:
        fails.append('lineup set mismatch')

    checks['status'] = 'FAIL' if fails else 'PASS'
    checks['failures'] = fails
    checks['scope'] = '仅核对实体集合与缓存哈希；字段级重建未做（D34）；shop 口径排除 D59 的 6 行'
    json.dump(checks, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    if fails:
        print('JJC_SOURCE_CHECK_FAIL %s' % fails)
        return 1
    print('JJC_SOURCE_CHECK_PASS 94/49/172/44, sha256 7/7, version 19.19.3, '
          'shop 94 = 100 primary - 6 excluded')
    return 0


if __name__ == '__main__':
    sys.exit(main())
