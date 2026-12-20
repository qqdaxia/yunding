#!/usr/bin/env python3
"""TFT 棋子跨表键只读一致性检查。

检查项（任一失败退出码 1，不写入任何文件）：
  X1 entity_key 严格为 tft:u:<sid>，且必须存在于 dim_v2/dim_tft_unit.csv
  X2 每行 sid 唯一，并与 dim_tft_unit.unit_id、entity_key 一致
  X3 legacy_key 可反向解析：非空 legacy_key 必须存在于 store/dim/dim_tft_champion.csv，
     且在 xwalk 内只能唯一映射回同一个 sid；legacy_key 为空时 in_dim 必须为 0
"""
import collections
import csv
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
XWALK = os.path.join(ROOT, 'store', 'dim_v2', 'dim_tft_unit_xwalk.csv')
DIM_UNIT = os.path.join(ROOT, 'store', 'dim_v2', 'dim_tft_unit.csv')
LEGACY_CHAMP = os.path.join(ROOT, 'store', 'dim', 'dim_tft_champion.csv')

REQUIRED = {'game', 'entity_key', 'sid', 'legacy_key', 'in_dim', 'confidence'}
failures = []


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def fail(code, detail):
    failures.append('%s %s' % (code, detail))


def main():
    for path in (XWALK, DIM_UNIT, LEGACY_CHAMP):
        if not os.path.exists(path):
            print('XWALK_CHECK_FAIL 缺少输入 %s' % os.path.relpath(path, ROOT))
            return 1

    xwalk = read_csv(XWALK)
    dim_units = read_csv(DIM_UNIT)
    legacy = read_csv(LEGACY_CHAMP)

    if not xwalk:
        fail('X0', 'xwalk 无数据行')
    missing = REQUIRED - set(xwalk[0]) if xwalk else set()
    if missing:
        fail('X0', 'xwalk 缺列 %s' % sorted(missing))
        for f in failures:
            print('FAIL %s' % f)
        print('XWALK_CHECK_FAIL %d' % len(failures))
        return 1

    dim_by_key = {r['unit_key']: r for r in dim_units}
    legacy_keys = {r['unit_key'] for r in legacy}

    sid_seen = {}
    legacy_seen = {}
    checked_entity = 0
    checked_legacy = 0

    for i, r in enumerate(xwalk, start=2):
        key = r['entity_key']
        sid = r['sid']
        # X1 entity_key 必须是严格单键且在 dim_tft_unit 中存在
        if r['game'] != 'tft':
            fail('X1', '第 %d 行 game=%r 非 tft' % (i, r['game']))
        if '#' in key:
            fail('X1', '第 %d 行出现复合键 %r' % (i, key))
        if key != 'tft:u:%s' % sid:
            fail('X1', '第 %d 行 entity_key=%r 与 sid=%r 不一致' % (i, key, sid))
        unit = dim_by_key.get(key)
        if unit is None:
            fail('X1', '第 %d 行 entity_key=%r 不在 dim_tft_unit' % (i, key))
        else:
            checked_entity += 1
            if str(unit['unit_id']) != sid:
                fail('X2', '第 %d 行 sid=%r != dim_tft_unit.unit_id=%r' % (
                    i, sid, unit['unit_id']))

        # X2 sid 唯一
        if sid in sid_seen:
            fail('X2', '第 %d 行 sid=%r 与第 %d 行重复' % (i, sid, sid_seen[sid]))
        sid_seen[sid] = i

        # X3 legacy_key 反向解析
        lk = r['legacy_key']
        if not lk:
            if r['in_dim'] != '0':
                fail('X3', '第 %d 行 legacy_key 为空但 in_dim=%r（应为 0）' % (i, r['in_dim']))
            continue
        if lk not in legacy_keys:
            fail('X3', '第 %d 行 legacy_key=%r 不在 dim_tft_champion' % (i, lk))
            continue
        if lk in legacy_seen:
            fail('X3', '第 %d 行 legacy_key=%r 与第 %d 行重复，无法反向唯一解析' % (
                i, lk, legacy_seen[lk]))
        legacy_seen[lk] = sid
        if r['in_dim'] != '1':
            fail('X3', '第 %d 行 legacy_key=%r 存在但 in_dim=%r（应为 1）' % (i, lk, r['in_dim']))
        checked_legacy += 1

    if failures:
        for f in failures:
            print('FAIL %s' % f)
        print('XWALK_CHECK_FAIL rows=%d failures=%d' % (len(xwalk), len(failures)))
        return 1

    dup_sid = [k for k, v in collections.Counter(r['sid'] for r in xwalk).items() if v > 1]
    print('XWALK_CHECK_PASS rows=%d unique_sid=%d entity_key_in_dim=%d/%d legacy_resolved=%d' % (
        len(xwalk), len(xwalk) - len(dup_sid), checked_entity, len(xwalk), checked_legacy))
    return 0


if __name__ == '__main__':
    sys.exit(main())
