#!/usr/bin/env python3
"""expand 增量采集的两处回归测试（2026-12-20）。

覆盖：
  1) merge 是 raw/matches + raw/matches_riot 的显式并集：基线一局不少、回填对局全部在场
  2) 合并只增不减守卫：基线 id 消失时中止且不落盘（不破坏原 matches.json）
  3) 规范化 id 去重（KR_ 前缀差异）、官方记录优先
  4) by-puuid 缓存按标签目录隔离：同一目录第二次运行新增为 0 且不回源、旧缓存不被覆盖；
     换新目录能取到新 id

用法：
  python3 tests/test_expand_merge.py -v
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import expand  # noqa: E402
import raw_partition as rp  # noqa: E402


def rec(rid, queue=1100, setn=19, players=8):
    return {
        'metadata': {'match_id': 'KR_%s' % rid},
        'info': {
            'queue_id': queue,
            'tft_set_number': setn,
            'game_datetime': 1797523200000,
            'participants': [{'puuid': 'p%d' % i, 'placement': i} for i in range(1, players + 1)],
        },
    }


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f)


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def ids_of(path):
    with open(path) as f:
        return {expand.canon(m['metadata']['match_id']) for m in json.load(f)}


class TestMergeUnion(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = self.td.name
        self.m = os.path.join(self.root, 'matches')
        self.r = os.path.join(self.root, 'matches_riot')
        self.out = os.path.join(self.root, 'matches.json')
        os.makedirs(self.m)
        os.makedirs(self.r)

    def tearDown(self):
        self.td.cleanup()

    def test_union_keeps_baseline_and_all_backfill(self):
        dump(os.path.join(self.m, 'KR_1.json'), rec(1))
        dump(os.path.join(self.m, 'KR_5.json'), rec(5))          # 本轮新增
        dump(os.path.join(self.m, 'KR_2.json'), rec(2, queue=1090))  # 非排位，应被丢弃
        dump(os.path.join(self.r, 'KR_3.json'), rec(3))          # 回填
        dump(os.path.join(self.r, 'KR_4.json'), rec(4))          # 回填
        dump(self.out, [rec(1), rec(3), rec(4)])                 # 既有基线 3 局

        total, dropped, missing = expand.merge(self.m, self.r, self.out, allow_shrink=False)

        self.assertEqual(total, 4)
        self.assertEqual(dropped, 1)
        self.assertEqual(missing, 0)
        self.assertEqual(ids_of(self.out), {'1', '3', '4', '5'})
        # 回填目录 2 局全部在场
        self.assertTrue({'3', '4'} <= ids_of(self.out))

    def test_guard_aborts_without_touching_output_when_baseline_lost(self):
        dump(os.path.join(self.m, 'KR_1.json'), rec(1))
        dump(self.out, [rec(1), rec(99)])                        # 99 没有任何文件 = 丢失
        before = read_bytes(self.out)

        with self.assertRaises(SystemExit) as cm:
            expand.merge(self.m, self.r, self.out, allow_shrink=False)
        self.assertIn('MERGE_GUARD_FAIL', str(cm.exception))
        self.assertIn('baseline_missing=1', str(cm.exception))
        self.assertEqual(read_bytes(self.out), before)            # 未落盘，原文件不动

    def test_guard_reports_backfill_missing(self):
        dump(os.path.join(self.r, 'KR_3.json'), rec(3, setn=18))  # 回填文件不合法 -> 会被过滤
        dump(self.out, [])
        # 回填 id 不在并集里，必须报 backfill_missing
        with self.assertRaises(SystemExit) as cm:
            expand.merge(self.m, self.r, self.out, allow_shrink=False)
        self.assertIn('backfill_missing=1', str(cm.exception))

    def test_canonical_dedupe_and_official_preferred(self):
        dump(os.path.join(self.r, 'KR_7.json'), rec(7))
        alt = rec(7)
        alt['metadata']['match_id'] = '7'                        # 非官方形态，同一规范化 id
        alt['metadata']['source'] = 'dakgg'
        dump(os.path.join(self.m, 'KR_7_alt.json'), alt)
        dump(self.out, [])

        total, _, missing = expand.merge(self.m, self.r, self.out, allow_shrink=False)
        self.assertEqual(total, 1)
        self.assertEqual(missing, 0)
        self.assertEqual(len(json.load(open(self.out))), 1)
        self.assertEqual(json.load(open(self.out))[0]['metadata']['match_id'], 'KR_7')


class TestMergePartitionSource(unittest.TestCase):
    """第三只读源回归（2026-12-24）：主 raw 里只存在于已封口分区的对局不得被判丢失。"""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = self.td.name
        self.m = os.path.join(self.root, 'matches')
        self.r = os.path.join(self.root, 'matches_riot')
        self.out = os.path.join(self.root, 'matches.json')
        os.makedirs(self.m)
        os.makedirs(self.r)

    def tearDown(self):
        self.td.cleanup()

    def _partition(self, dt, hour):
        return os.path.join(self.root, 'incremental', 'dt=' + dt, 'hour=' + hour)

    def test_sealed_partition_only_id_kept_without_guard(self):
        dump(os.path.join(self.m, 'KR_1.json'), rec(1))
        pdir = self._partition('2026-12-23', '02')
        dump(os.path.join(pdir, '42.json'), rec(42))
        rp.seal_partition(self.root, '2026-12-23', '02')
        dump(self.out, [rec(1), rec(42)])                    # 42 只存在于已封口分区

        total, dropped, missing = expand.merge(self.m, self.r, self.out, allow_shrink=False)

        self.assertEqual(total, 2)
        self.assertEqual(dropped, 0)
        self.assertEqual(missing, 0)
        self.assertEqual(ids_of(self.out), {'1', '42'})

    def test_open_partition_skipped(self):
        pdir = self._partition('2026-12-23', '05')           # 无 _SUCCESS = open，不并入也不报错
        dump(os.path.join(pdir, '8.json'), rec(8))
        dump(self.out, [])

        total, _, missing = expand.merge(self.m, self.r, self.out, allow_shrink=False)

        self.assertEqual(total, 0)
        self.assertEqual(missing, 0)
        self.assertEqual(ids_of(self.out), set())

    def test_failed_partition_fails_closed(self):
        pdir = self._partition('2026-12-23', '03')
        os.makedirs(pdir)
        with open(os.path.join(pdir, '_FAILED'), 'w') as f:
            f.write('boom')
        dump(self.out, [])
        before = read_bytes(self.out)

        with self.assertRaises(SystemExit) as cm:
            expand.merge(self.m, self.r, self.out, allow_shrink=False)
        self.assertIn('MERGE_PARTITION_FAILED', str(cm.exception))
        self.assertEqual(read_bytes(self.out), before)

    def test_corrupt_partition_fails_closed(self):
        pdir = self._partition('2026-12-23', '04')
        os.makedirs(pdir)
        dump(os.path.join(pdir, '_SUCCESS'), {'schema_version': 1})  # 缺 _manifest.json
        dump(self.out, [])
        before = read_bytes(self.out)

        with self.assertRaises(SystemExit) as cm:
            expand.merge(self.m, self.r, self.out, allow_shrink=False)
        self.assertIn('MERGE_PARTITION_CORRUPT', str(cm.exception))
        self.assertEqual(read_bytes(self.out), before)

    def test_guard_message_mentions_three_sources(self):
        dump(self.out, [rec(99)])
        with self.assertRaises(SystemExit) as cm:
            expand.merge(self.m, self.r, self.out, allow_shrink=False)
        msg = str(cm.exception)
        self.assertIn('MERGE_GUARD_FAIL', msg)
        self.assertIn('raw/incremental', msg)


class TestCacheIsolation(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = self.td.name
        self.calls = []

    def tearDown(self):
        self.td.cleanup()

    def fake_fetch(self, payload):
        def _f(url, path):
            self.calls.append(path)
            dump(path, payload)
            return json.loads(json.dumps(payload))
        return _f

    def test_second_run_same_dir_adds_zero_and_keeps_cache(self):
        cdir = os.path.join(self.root, 'by_puuid', '20261220')
        first = expand.collect_ids(['p1'], cdir, fetch=self.fake_fetch(['KR_11', 'KR_12']))
        self.assertEqual(first, ['KR_11', 'KR_12'])
        self.assertEqual(len(self.calls), 1)
        cached = read_bytes(os.path.join(cdir, 'p1.json'))

        # 详情已落盘 -> have 含这两局；同目录第二次运行：新增 0，且不回源
        calls_before = len(self.calls)
        second = expand.collect_ids(['p1'], cdir, have={'11', '12'},
                                    fetch=self.fake_fetch(['KR_11', 'KR_12']))
        self.assertEqual(second, [])
        self.assertEqual(len(self.calls), calls_before)           # 命中缓存，零请求
        self.assertEqual(read_bytes(os.path.join(cdir, 'p1.json')), cached)  # 旧缓存不被重写
        self.assertFalse(os.path.exists(os.path.join(self.root, 'by_puuid_done')))

    def test_new_cache_dir_sees_new_ids(self):
        d1 = os.path.join(self.root, 'by_puuid', '20261220')
        d2 = os.path.join(self.root, 'by_puuid', '20261221')
        expand.collect_ids(['p1'], d1, fetch=self.fake_fetch(['KR_11', 'KR_12']))
        old = read_bytes(os.path.join(d1, 'p1.json'))

        new = expand.collect_ids(['p1'], d2, have={'11', '12'},
                                 fetch=self.fake_fetch(['KR_12', 'KR_13']))
        self.assertEqual(new, ['KR_13'])
        self.assertEqual(read_bytes(os.path.join(d1, 'p1.json')), old)  # 旧目录只读

    def test_cache_root_is_date_scoped(self):
        a = expand.cache_root(raw=os.path.join(self.root, 'raw'), tag='20261220')
        b = expand.cache_root(raw=os.path.join(self.root, 'raw'), tag='20261221')
        self.assertNotEqual(a, b)
        self.assertIn(os.path.join('by_puuid', '20261220'), a)

    def test_canonical_have_filters_kr_prefix(self):
        cdir = os.path.join(self.root, 'by_puuid', '20261220')
        new = expand.collect_ids(['p1'], cdir, have={'8501489460'},
                                 fetch=self.fake_fetch(['KR_8501489460', 'KR_8501489461']))
        self.assertEqual(new, ['KR_8501489461'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
