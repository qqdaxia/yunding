#!/usr/bin/env python3
"""G7 切片感知基线比对的回归测试（2026-12-20 / D50）。

覆盖四类判定：
  1) 同 slice + 同 result_hash → pass
  2) 同 slice + 异 result_hash → fail（非确定性）
  3) 异 slice（数据增量）→ pass + G7_SLICE_CHANGED，并写出待确认基线 next 文件
  4) 基线缺失 / 字段不全 / reason 空 / deviations 非法 → fail

用法：
  python3 -m pytest tests/test_g7_baseline.py -q
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import eval as eval_mod  # noqa: E402

H = 'a' * 64
S = 'c' * 64


def baseline(path, **over):
    b = {'slice_sha256': S, 'result_hash': H, 'recorded_at': '2026-12-20T19:26:11+08:00',
         'reason': '测试基线', 'deviations': ['D50']}
    b.update(over)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(b, f)
    return b


class G7BaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = os.path.join(self.tmp.name, 'g7_baseline.json')
        self.n = os.path.join(self.tmp.name, 'g7_baseline.next.json')

    def tearDown(self):
        self.tmp.cleanup()

    def gate(self, h, s):
        return eval_mod.g7_gate(h, s, self.p, self.n)

    def test_pass_same_slice_same_hash(self):
        baseline(self.p)
        g = self.gate(H, S)
        self.assertEqual(g['status'], 'pass', g)
        self.assertNotIn('warning', g)
        self.assertFalse(os.path.exists(self.n))

    def test_fail_same_slice_diff_hash(self):
        baseline(self.p)
        g = self.gate('b' * 64, S)
        self.assertEqual(g['status'], 'fail', g)
        self.assertEqual(g['reason'], 'result_hash_mismatch')
        self.assertFalse(os.path.exists(self.n))

    def test_pass_slice_changed_with_warning_and_next(self):
        baseline(self.p)
        g = self.gate('b' * 64, 'd' * 64)
        self.assertEqual(g['status'], 'pass', g)
        self.assertEqual(g['warning'], 'G7_SLICE_CHANGED')
        self.assertTrue(os.path.exists(self.n))
        nb = json.load(open(self.n, encoding='utf-8'))
        self.assertEqual(nb['slice_sha256'], 'd' * 64)
        self.assertEqual(nb['result_hash'], 'b' * 64)
        for k in ('recorded_at', 'reason', 'deviations'):
            self.assertIn(k, nb)
        # 正式基线不被 eval 改写
        self.assertEqual(json.load(open(self.p, encoding='utf-8'))['result_hash'], H)

    def test_fail_missing(self):
        g = self.gate(H, S)
        self.assertEqual(g['status'], 'fail', g)
        self.assertEqual(g['reason'], 'baseline_missing')

    def test_fail_incomplete(self):
        with open(self.p, 'w', encoding='utf-8') as f:
            json.dump({'result_hash': H, 'reason': 'x', 'deviations': []}, f)
        g = self.gate(H, S)
        self.assertEqual(g['status'], 'fail', g)
        self.assertIn('baseline_incomplete', g['reason'])
        self.assertIn('slice_sha256', g['reason'])

    def test_fail_reason_empty(self):
        baseline(self.p, reason='   ')
        g = self.gate(H, S)
        self.assertEqual(g['status'], 'fail', g)
        self.assertEqual(g['reason'], 'baseline_reason_empty')

    def test_fail_deviations_invalid(self):
        baseline(self.p, deviations='D50')
        g = self.gate(H, S)
        self.assertEqual(g['status'], 'fail', g)
        self.assertEqual(g['reason'], 'baseline_deviations_invalid')

    def test_gate_does_not_write_baseline(self):
        b0 = baseline(self.p)
        mt = os.path.getmtime(self.p)
        self.gate('b' * 64, S)
        self.gate('b' * 64, 'd' * 64)
        with open(self.p, encoding='utf-8') as f:
            self.assertEqual(json.load(f), b0)
        self.assertEqual(os.path.getmtime(self.p), mt)


if __name__ == '__main__':
    unittest.main()
