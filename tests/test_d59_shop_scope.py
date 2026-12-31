# -*- coding: utf-8 -*-
"""D59 回归：6 个 JJC 特殊单位的在售/商店口径排除清单。

锁死三件事：
  1. 清单本身（18568–18573）与「保留行、不改值」的约束；
  2. 排除函数在 id / unit_key / 名称 / 维表行四种入参下都生效，且只影响在售口径；
  3. 真实维表与官方 94 可购在排除后仍然自洽（94 = 100 primary shop − 6）。

另有一条静态守卫：src/ 里凡出现 is_shop 的文件必须走 shop_scope，
防止以后有人绕过排除表直接按 is_shop 统计。
"""
import csv
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import shop_scope  # noqa: E402

UNIT_V2 = os.path.join(ROOT, 'store', 'dim_v2', 'dim_jjc_unit.csv')
CHAMPION = os.path.join(ROOT, 'store', 'dim', 'dim_jjc_champion.csv')
EVIDENCE = os.path.join(ROOT, 'state', 'd35_absence_evidence.json')


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def test_excluded_ids_are_the_six_consecutive_units():
    assert shop_scope.EXCLUDED_UNIT_IDS == ('18568', '18569', '18570', '18571', '18572', '18573')
    assert len(shop_scope.EXCLUDED_UNIT_KEYS) == 6
    assert shop_scope.EXCLUDED_UNIT_KEYS == {'jjc:u:%s' % i for i in shop_scope.EXCLUDED_UNIT_IDS}
    assert shop_scope.EXCLUDED_UNIT_NAMES == {'架子鼓', '手风琴', '班卓琴', '小号', '峡谷先锋', '科加斯'}


def test_metadata_declares_rule_and_no_data_change():
    meta = shop_scope.metadata()
    assert meta['rule'] == 'D59'
    assert meta['data_changed'] is False
    assert meta['evidence'] == 'state/d35_absence_evidence.json'
    assert meta['label'] == '非官方、不可用于任何在售/商店口径'
    assert meta['unit_ids'] == list(shop_scope.EXCLUDED_UNIT_IDS)


@pytest.mark.parametrize('probe', [
    '18568',                        # id
    'jjc:u:18573',                  # unit_key
    '峡谷先锋',                      # 名称
    {'unit_id': '18571', 'name': '小号'},
    {'chess_id': '18572', 'name': '峡谷先锋'},
])
def test_is_excluded_hits_all_four_input_forms(probe):
    assert shop_scope.is_excluded(probe) is True


@pytest.mark.parametrize('probe', [
    '11550', 'jjc:u:11550', '伊莉丝', '', {'unit_id': '11550', 'name': '伊莉丝'}, None,
])
def test_is_excluded_ignores_normal_units(probe):
    assert shop_scope.is_excluded(probe) is False


def test_shop_rows_drops_exactly_the_six():
    rows = [{'unit_id': '11550', 'name': '伊莉丝', 'is_shop': '1'},
            {'unit_id': '18568', 'name': '架子鼓', 'is_shop': '1'},
            {'unit_id': '18575', 'name': '地狱偶像', 'is_shop': '0'},
            {'unit_id': '18573', 'name': '科加斯', 'is_shop': '1'}]
    kept = shop_scope.shop_rows(rows)
    assert [r['unit_id'] for r in kept] == ['11550', '18575']
    assert shop_scope.scoped_count(rows) == 1          # 只在售口径：11550
    assert shop_scope.scoped_count(rows, shop_only=False) == 2


def test_violations_flags_rows_still_in_scope():
    planted = [{'unit_key': 'jjc:u:18569', 'name': '手风琴', 'is_shop': '1'}]
    assert shop_scope.violations(planted) == planted
    assert shop_scope.violations([{'unit_key': 'jjc:u:11550', 'name': '伊莉丝'}]) == []


# ------------------------------------------------------------------ 真实维表
def test_real_dim_v2_rows_kept_with_original_values():
    """D59：不删行、不改 is_shop；6 行仍是 is_shop=1、cost=1–5、19.19.2 来源。"""
    rows = read_csv(UNIT_V2)
    assert len(rows) == 487
    assert sum(r['is_shop'] == '1' for r in rows) == 467
    hit = [r for r in rows if r['unit_id'] in shop_scope.EXCLUDED_UNIT_IDS]
    assert len(hit) == 6
    assert [r['cost'] for r in hit] == ['1', '2', '3', '4', '5', '5']
    assert all(r['is_shop'] == '1' and r['patch_id'] == 'jjc:19.19.2' for r in hit)
    assert all(r['unit_key'] == 'jjc:u:%s' % r['unit_id'] for r in hit)


def test_real_shop_denominator_equals_official_94():
    """排除 6 行后，dim_v2 的 primary 在售集合 = 官方 94 可购。"""
    rows = read_csv(UNIT_V2)
    primary_shop = [r for r in rows if r['is_shop'] == '1' and r['is_primary'] == '1']
    assert len(primary_shop) == 100
    assert shop_scope.scoped_count(primary_shop) == 94
    assert len(read_csv(CHAMPION)) == 94


def test_official_champion_table_has_no_excluded_rows():
    champs = read_csv(CHAMPION)
    assert shop_scope.violations(champs) == []
    assert shop_scope.violations([{'unit_id': r['chess_id']} for r in champs]) == []


# ------------------------------------------------------- 静态守卫：不许绕过
def test_src_shop_filters_go_through_shop_scope():
    offenders = []
    src = os.path.join(ROOT, 'src')
    for name in sorted(os.listdir(src)):
        if not name.endswith('.py'):
            continue
        text = open(os.path.join(src, name), encoding='utf-8').read()
        if 'is_shop' not in text:
            continue
        if name == 'shop_scope.py':
            continue
        if 'import shop_scope' in text:
            continue
        offenders.append(name)
    assert offenders == [], '以下文件直接按 is_shop 统计、未走 shop_scope 排除表：%s' % offenders


# ------------------------------------------------------------ 证据文件联动
@pytest.mark.skipif(not os.path.exists(EVIDENCE), reason='state/ 不入公开仓，证据联动只在 live 工作副本执行')
def test_evidence_records_d59_decision():
    ev = json.load(open(EVIDENCE, encoding='utf-8'))
    assert ev['decision']['rule'] == 'D59'
    assert ev['decision']['values_changed'] is False
    assert ev['decision']['rows_deleted'] is False
    assert ev['exclusion_list']['list_matches_derived'] is True
    assert sorted(ev['exclusion_list']['unit_ids']) == sorted(shop_scope.EXCLUDED_UNIT_IDS)
    assert all(c['shop_scope_usable'] is False for c in ev['candidates'])
    assert ev['shop_scope_counts']['is_shop_1_stored'] == 467
    assert ev['shop_scope_counts']['shop_usable_rows'] == 461
    assert ev['shop_scope_counts']['primary_shop_usable_rows'] == 94
