#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""19.3 切换演练的回归闸门：跑一遍隔离演练，锁定“已通过的条款”和“已知缺口”。

设计意图：
  - PASS 步骤减少 → 说明版本泛化/fail-closed 被改坏，测试失败；
  - 缺口被修掉（GAP 变 PASS）→ 测试同样失败，提示把 docs/patch_193_drill_report.md
    与 docs/patch-agnostic-contract.md 的结论一起更新，避免文档与代码漂移。

用法：
  python3 -m pytest tests/test_patch_switch_193.py -q
  # 只跑演练、输出明细：
  python3 tests/drill_patch_193.py --root /tmp/patch193_drill --json /tmp/patch193_drill/result.json
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRILL = os.path.join(ROOT, 'tests', 'drill_patch_193.py')

# 演练共有 27 步（A5 + B5 + C3 + D2 + E1 + F7 + G3 + S0）
EXPECTED_STEPS = 27
# 当前已知并且已被文档登记的缺口（docs/patch_193_drill_report.md §4）
EXPECTED_GAPS = {
    'GAP-01': 'C1 日历写入即切换发布口径，T0 前 19.2 报告被判 no_version',
    'GAP-02': 'C2 未到 T0 也能发 19.3 报告（无生效时刻门）',
    'GAP-03': 'C3 T0 写错无校验（可照搬 19.2 的 05:00）',
    'GAP-04': 'D1 完整 patch 只看局数，不看 ≥7 天 / coverage_ratio ≥0.70',
    'GAP-05': 'E1 无 coverage_start_source / n_complete，覆盖起点不可证时无法降级',
    'GAP-06': 'F6 G7 基线人工 accept 无命令、无留痕、next 可残留',
    'GAP-07': 'B5 日历双源（config / patch 维表）不一致无一致性校验',
    'GAP-08': 'B4 发布链路仍有多处写死 19.2（D12 未闭环）',
    'GAP-09': 'G3 audit 无子集/dry-run 模式，演练覆盖不到数据层审计',
}


@pytest.fixture(scope='module')
def drill(tmp_path_factory):
    root = tmp_path_factory.mktemp('patch193_drill')
    out = os.path.join(str(root), 'result.json')
    p = subprocess.run([sys.executable, DRILL, '--root', str(root), '--json', out],
                       capture_output=True, text=True, cwd=ROOT)
    assert p.returncode == 0, (p.stdout + p.stderr)[-3000:]
    with open(out, encoding='utf-8') as f:
        return json.load(f)


def test_drill_step_count(drill):
    assert len(drill['steps']) == EXPECTED_STEPS, [s['id'] for s in drill['steps']]


def test_drill_no_unregistered_failure(drill):
    """除登记缺口外不允许出现 FAIL / BLOCK（FAIL 代表演练环境或脚本本身错）。"""
    bad = [s['id'] for s in drill['steps'] if s['status'] in ('FAIL', 'BLOCK')]
    assert bad == [], [(s['id'], s['actual']) for s in drill['steps'] if s['id'] in bad]


def test_drill_gap_set_unchanged(drill):
    """缺口集合必须与文档登记一致：修掉或新增缺口都要同步文档与预期。"""
    got = {s['gap']: s['id'] for s in drill['steps'] if s['status'] == 'GAP'}
    assert set(got) == set(EXPECTED_GAPS), got
    for gid, step in got.items():
        assert EXPECTED_GAPS[gid].split()[0] == step, (gid, step, EXPECTED_GAPS[gid])


def test_drill_production_untouched(drill):
    """S0：演练全程不得改动生产 state/raw/config。"""
    s0 = [s for s in drill['steps'] if s['id'] == 'S0']
    assert s0 and s0[0]['status'] == 'PASS', s0


def test_drill_fail_closed_core(drill):
    """核心 fail-closed 条款必须成立（这些不属于缺口，而是已经有效的行为）。"""
    by_id = {s['id']: s for s in drill['steps']}
    for sid in ('A2', 'A3', 'B1', 'B2', 'B3', 'D2', 'F1', 'F2', 'F3', 'F4', 'F5', 'F7', 'G1'):
        assert by_id[sid]['status'] == 'PASS', (sid, by_id[sid]['actual'])
