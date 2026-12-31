# -*- coding: utf-8 -*-
"""C10 假告警回归：JJC 强化源按「文件存在 + sha256」判定。

背景：旧检查写死「19.19.3 未出强化表」，而 raw/jjc_19193/hex_19193.js 就是
19.19.3 强化源（364 条，sha256 与 state/jjc_19193_sources.json 登记一致）。
本测试覆盖三态：存在且哈希一致 / 文件缺失 / 哈希不符，并锁死真实仓不报假告警。
"""
import hashlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import alias_check  # noqa: E402
import name_resolve as nr  # noqa: E402

CONTENT = b'{"version":"19.19.3","season":"S20","setId":"19","data":{}}'

# raw/ 与 state/ 不入公开仓，公开副本里这两项实仓断言应跳过
HAVE_LIVE_CACHE = (os.path.exists(os.path.join(ROOT, 'raw', 'jjc_19193', alias_check.AUGMENT_SRC))
                   and os.path.exists(os.path.join(ROOT, 'state', 'jjc_19193_sources.json')))
needs_live_cache = pytest.mark.skipif(
    not HAVE_LIVE_CACHE, reason='raw/ 与 state/ 不入公开仓，实仓断言只在 live 工作副本执行')


@pytest.fixture(autouse=True)
def _restore_module_state():
    """c10_patch 直接写模块级 failures/notes，用后复原避免污染其它用例。"""
    f0 = list(alias_check.failures)
    n0 = list(alias_check.notes)
    yield
    alias_check.failures[:] = f0
    alias_check.notes[:] = n0


def build_root(tmp_path, registry_hash='auto', write_source=True, write_registry=True):
    raw = tmp_path / 'raw' / 'jjc_19193'
    raw.mkdir(parents=True)
    if write_source:
        (raw / alias_check.AUGMENT_SRC).write_bytes(CONTENT)
    state = tmp_path / 'state'
    state.mkdir()
    if write_registry:
        h = hashlib.sha256(CONTENT).hexdigest() if registry_hash == 'auto' else registry_hash
        reg = {'game': 'jjc', 'patch': '19.19.3',
               'files': {alias_check.AUGMENT_SRC: {'sha256': h, 'bytes': len(CONTENT)}}}
        (state / 'jjc_19193_sources.json').write_text(
            json.dumps(reg, ensure_ascii=False), encoding='utf-8')
    return str(tmp_path)


# ------------------------------------------------------------------ 三态直判
def test_source_present_hash_ok(tmp_path):
    src = alias_check.jjc_augment_source(build_root(tmp_path))
    assert src['path_exists'] is True
    assert src['state'] == 'ok'
    assert src['actual_sha256'] == hashlib.sha256(CONTENT).hexdigest()
    assert src['expected_sha256'] == src['actual_sha256']


def test_source_missing(tmp_path):
    src = alias_check.jjc_augment_source(build_root(tmp_path, write_source=False))
    assert src['path_exists'] is False
    assert src['state'] == 'missing'
    assert src['actual_sha256'] is None


def test_source_hash_mismatch(tmp_path):
    src = alias_check.jjc_augment_source(build_root(tmp_path, registry_hash='0' * 64))
    assert src['path_exists'] is True
    assert src['state'] == 'hash_mismatch'
    assert src['expected_sha256'] == '0' * 64
    assert src['actual_sha256'] != src['expected_sha256']


def test_registry_missing_fails_closed(tmp_path):
    src = alias_check.jjc_augment_source(build_root(tmp_path, write_registry=False))
    assert src['state'] == 'hash_mismatch'
    assert src['expected_sha256'] is None


# ------------------------------------------------------------- C10 全链行为
@needs_live_cache
def test_c10_real_repo_no_false_alarm():
    alias_check.failures.clear()
    alias_check.notes.clear()
    alias_check.c10_patch(nr.NameIndex(), ROOT)
    c10_fail = [f for f in alias_check.failures if f['check'] == 'C10']
    assert c10_fail == [], '真实仓 JJC 强化源齐备，不应报 C10：%s' % c10_fail
    assert not any('未出强化表' in n for n in alias_check.notes), '旧假告警文案仍在：%s' % alias_check.notes
    assert any('sha256' in n and '19.19.3 源' in n for n in alias_check.notes)


def test_c10_missing_source_fails(tmp_path):
    root = build_root(tmp_path, write_source=False)
    alias_check.failures.clear()
    alias_check.notes.clear()
    alias_check.c10_patch(nr.NameIndex(), root)
    c10 = [f['detail'] for f in alias_check.failures if f['check'] == 'C10']
    assert len(c10) == 1 and '缺失' in c10[0], c10


def test_c10_hash_mismatch_fails(tmp_path):
    root = build_root(tmp_path, registry_hash='f' * 64)
    alias_check.failures.clear()
    alias_check.notes.clear()
    alias_check.c10_patch(nr.NameIndex(), root)
    c10 = [f['detail'] for f in alias_check.failures if f['check'] == 'C10']
    assert len(c10) == 1 and '哈希不符' in c10[0], c10


# ------------------------------------------------------- 真实仓源的事实锁死
@needs_live_cache
def test_real_source_matches_registry():
    src = alias_check.jjc_augment_source(ROOT)
    assert src['state'] == 'ok'
    assert src['bytes'] == 161569
    assert src['actual_sha256'] == '40aec22f941244080b6dc45d72b50e2379ca5748b512da2ee6d378fdb12e4ddb'
