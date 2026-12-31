#!/usr/bin/env python3
"""MDE80 自检的单元测试（2026-12-25）。

覆盖三类：
  1) 数值正确性：CR0 对局簇稳健 SE 与 MDE80=2.8016×SE_CR0，用手算已知答案 + 独立实现交叉验证；
  2) 阈值边界：MDE80 与 0.10 的 pass/fail 判定在边界两侧川流稳定（含四舍五入后的边界）；
  3) 缺失字段报错：mde80 字段缺失/非法一律 fail-closed 报错，不静默跳过。

用法：
  python3 -m pytest tests/test_mde80.py -q
"""
import math
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import hypotheses as H  # noqa: E402


def ref_se(a, b):
    """独立实现：逐簇累加影响函数，用于交叉验证 cr0_se。"""
    na, nb = len(a), len(b)
    ma = sum(p for _, p in a) / na
    mb = sum(p for _, p in b) / nb
    cl = {}
    for m, p in a:
        cl.setdefault(m, []).append((p - ma) / na)
    for m, p in b:
        cl.setdefault(m, []).append(-(p - mb) / nb)
    g = len(cl)
    ss = sum(sum(v) ** 2 for v in cl.values())
    return math.sqrt(ss * g / (g - 1.0))


class Cr0SeTest(unittest.TestCase):
    def test_coef_matches_normal_quantiles(self):
        # z(0.975)=1.959964, z(0.80)=0.841621 → 2.801585，取 2.8016
        self.assertAlmostEqual(H.MDE80_COEF, 1.959964 + 0.841621, places=3)
        self.assertEqual(H.MDE80_COEF, 2.8016)
        self.assertEqual(H.MDE80_MIN_EFFECT, 0.10)

    def test_hand_computed_known_answer(self):
        # 3 局各 1 a / 1 b：a=(1,3,2) 均值 2，b=(3,5,7) 均值 5，Δ=−3
        # 簇和 m1=−1/3+2/3=1/3，m2=1/3+0=1/3，m3=0−2/3=−2/3 → Σ=2/3
        # Var=(2/3)·3/(3−1)=1 → SE=1 → MDE80=2.8016
        a = [('m1', 1.0), ('m2', 3.0), ('m3', 2.0)]
        b = [('m1', 3.0), ('m2', 5.0), ('m3', 7.0)]
        se, g = H.cr0_se(a, b)
        self.assertEqual(g, 3)
        self.assertAlmostEqual(se, 1.0, places=12)
        out = H.mde80(a, b)
        self.assertEqual(out['se_cr0'], 1.0)
        self.assertEqual(out['mde80'], 2.8016)  # 2.8016 × 1.0
        self.assertEqual(out['status'], 'fail')
        self.assertEqual(out['g_clusters'], 3)
        self.assertEqual(out['n_a'], 3)
        self.assertEqual(out['n_b'], 3)

    def test_matches_independent_reference(self):
        # 30 局，簇内两臂行数不等，含同局两臂并存（簇内影响函数必须相加而不是相减抵消）
        a, b = [], []
        for i in range(30):
            m = 'm%02d' % i
            a.append((m, float(1 + (i * 7) % 8)))
            a.append((m, float(1 + (i * 5) % 8)))
            b.append((m, float(1 + (i * 3) % 8)))
        se, g = H.cr0_se(a, b)
        self.assertEqual(g, 30)
        self.assertAlmostEqual(se, ref_se(a, b), places=12)
        self.assertEqual(H.mde80(a, b)['se_cr0'], round(se, 6))

    def test_zero_variance_is_error(self):
        a = [('m1', 1.0), ('m2', 2.0)]
        b = [('m1', 1.0), ('m2', 2.0)]
        with self.assertRaises(SystemExit) as ctx:
            H.cr0_se(a, b)
        self.assertIn('MDE80_VAR_INVALID', str(ctx.exception))

    def test_too_few_rows_or_clusters_is_error(self):
        with self.assertRaises(SystemExit) as ctx:
            H.cr0_se([('m1', 1.0)], [('m1', 2.0), ('m2', 3.0)])
        self.assertIn('MDE80_NO_DATA', str(ctx.exception))
        # 单簇（G=1）无法做 G/(G−1) 校正
        with self.assertRaises(SystemExit) as ctx:
            H.cr0_se([('m1', 1.0), ('m1', 2.0)], [('m1', 3.0), ('m1', 4.0)])
        self.assertIn('MDE80_CLUSTERS_TOO_FEW', str(ctx.exception))


class ThresholdBoundaryTest(unittest.TestCase):
    def test_exact_boundary_is_pass(self):
        v, status = H.mde80_value(0.10 / 2.8016)
        self.assertEqual(v, 0.1)
        self.assertEqual(status, 'pass')

    def test_just_below_and_above_boundary(self):
        self.assertEqual(H.mde80_value(0.0999 / 2.8016)[1], 'pass')
        v, status = H.mde80_value(0.1001 / 2.8016)
        self.assertEqual(v, 0.1001)
        self.assertEqual(status, 'fail')

    def test_rounding_does_not_flip_verdict(self):
        # 四舍五入到 4 位后落在 0.10 上仍判 pass；越过 0.10 才算 fail
        self.assertEqual(H.mde80_value(0.100004 / 2.8016)[1], 'pass')
        self.assertEqual(H.mde80_value(0.10005 / 2.8016)[1], 'fail')

    def test_bad_se_is_error(self):
        for bad in (0, -1.0, float('nan'), float('inf'), '0.1', None, True):
            with self.assertRaises(SystemExit) as ctx:
                H.mde80_value(bad)
            self.assertIn('MDE80_SE_INVALID', str(ctx.exception))


class MissingFieldTest(unittest.TestCase):
    OK = {'coef': 2.8016, 'se_cr0': 0.0357, 'mde80': 0.1, 'min_effect': 0.10, 'status': 'pass'}

    def test_ok_record_passes(self):
        self.assertEqual(H.require_mde80({'mde80': dict(self.OK)}, 'H1')['status'], 'pass')

    def test_missing_whole_block_is_error(self):
        for rec in ({}, {'delta': -0.8}, None, {'mde80': None}, {'mde80': []}):
            with self.assertRaises(SystemExit) as ctx:
                H.require_mde80(rec, 'H1')
            self.assertIn('MDE80_MISSING', str(ctx.exception))

    def test_missing_single_field_is_error(self):
        for k in H.MDE80_FIELDS:
            rec = {'mde80': {x: y for x, y in self.OK.items() if x != k}}
            with self.assertRaises(SystemExit) as ctx:
                H.require_mde80(rec, 'H1')
            self.assertIn('MDE80_MISSING', str(ctx.exception))
            self.assertIn(k, str(ctx.exception))

    def test_invalid_value_is_error(self):
        for k, bad in (('se_cr0', float('nan')), ('mde80', float('inf')),
                       ('coef', None), ('se_cr0', -0.01), ('mde80', 0)):
            rec = {'mde80': dict(self.OK, **{k: bad})}
            with self.assertRaises(SystemExit) as ctx:
                H.require_mde80(rec, 'H1')
            self.assertIn('MDE80_INVALID', str(ctx.exception))

    def test_status_inconsistent_is_error(self):
        # 0.1005 > 0.10 必须是 fail；写成 pass 即报错，避免自检结论被手改
        rec = {'mde80': dict(self.OK, mde80=0.1005, status='pass')}
        with self.assertRaises(SystemExit) as ctx:
            H.require_mde80(rec, 'H1')
        self.assertIn('MDE80_INCONSISTENT', str(ctx.exception))


class PipelineWiringTest(unittest.TestCase):
    """compute() 必须给每个假设挂上自检字段；自检构造缺字段时链路必须报错。"""

    def data(self):
        ids = {'m%02d' % i for i in range(40)}
        U, T = [], []
        for i in range(40):
            m = 'm%02d' % i
            for j, pu in enumerate(('p%d' % i, 'q%d' % i)):
                place = str(1 + (i + j) % 8)
                items = 'A|B|C' if j == 0 else 'A|B'
                U.append({'match_id': m, 'puuid': pu, 'placement': place,
                          'character_id': 'TFT_Alpha' if j == 0 else 'TFT_Beta',
                          'items': items})
                T.append({'match_id': m, 'trait': 'DA_KDA19',
                          'num_units': '6' if j == 0 else '4', 'placement': place})
        return ids, U, T

    def test_all_hypotheses_get_mde80(self):
        ids, U, T = self.data()
        cost = {'tftalpha': 5, 'tftbeta': 4}
        res = H.compute(ids, U, T, cost)
        for k in ('H1', 'H2', 'H3'):
            self.assertIn('mde80', res[k], k)
            H.require_mde80(res[k], k)
            self.assertGreater(res[k]['mde80']['mde80'], 0)
            # 判级字段与自检解耦：自检不写回 verdict / gate_met
            self.assertIn('verdict', res[k])
            self.assertIn('delta', res[k])

    def test_missing_field_aborts_pipeline(self):
        ids, U, T = self.data()
        bad = {'coef': 2.8016, 'mde80': 0.2, 'min_effect': 0.10, 'status': 'fail'}  # 缺 se_cr0
        with mock.patch.object(H, 'mde80', return_value=bad):
            with self.assertRaises(SystemExit) as ctx:
                H.compute(ids, U, T, {'tftalpha': 5, 'tftbeta': 4})
        self.assertIn('MDE80_MISSING', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
