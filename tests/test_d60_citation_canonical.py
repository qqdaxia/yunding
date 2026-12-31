# -*- coding: utf-8 -*-
"""D60 回归：引用计数唯一口径 =「git 跟踪的 *.csv 文件」，脚本输出 canonical。

D60 裁定：阿卡丽 51 处 / 39 行 / 17 文件；历史「60 处」无来源、不再使用。
本测试锁三件事：
  1. 脚本把 csv_only 标成 canonical，且 canonical 值与该口径逐项相等（临时 git 仓复算）；
  2. 计数定义写在文档里（docs/naming_checks.md §7），与脚本常量一致；
  3. live 工作副本的实测值仍是 51/39/17（state/ 不存在时跳过）。
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import count_name_citations as cc  # noqa: E402

DOC = os.path.join(ROOT, 'docs', 'naming_checks.md')
STATE = os.path.join(ROOT, 'state', 'citation_count.json')


def git(cwd, *args):
    subprocess.run(['git'] + list(args), cwd=cwd, check=True, capture_output=True)


def test_canonical_scope_is_csv_only():
    assert cc.CANONICAL_SCOPE == 'csv_only'
    assert cc.CANONICAL_DEFINITION == 'git 跟踪的 *.csv 文件'
    names = [n for n, _ in cc.scopes([])]
    assert cc.CANONICAL_SCOPE in names
    assert '60' in cc.DEPRECATED


def test_main_marks_csv_scope_as_canonical(tmp_path, monkeypatch):
    """临时仓里放 csv / md 各一份：canonical 必须取 csv 口径，而不是全部文件口径。"""
    repo = tmp_path / 'repo'
    repo.mkdir()
    git(str(repo), 'init', '-q')
    (repo / 'a.csv').write_text('名\n阿卡丽\n阿卡丽\n', encoding='utf-8')
    (repo / 'b.csv').write_text('阿卡丽,阿卡丽\n', encoding='utf-8')
    (repo / 'note.md').write_text('阿卡丽 阿卡丽 阿卡丽\n', encoding='utf-8')
    git(str(repo), 'add', '-A')

    out = tmp_path / 'citation_count.json'
    monkeypatch.setattr(cc, 'ROOT', str(repo))
    monkeypatch.setattr(cc, 'OUT', str(out))
    monkeypatch.setattr(sys, 'argv', ['count_name_citations.py'])
    assert cc.main() == 0

    data = json.loads(out.read_text(encoding='utf-8'))
    canon = data['canonical']
    assert canon['scope'] == 'csv_only'
    assert canon['definition'] == 'git 跟踪的 *.csv 文件'
    assert canon['values']['阿卡丽'] == {'occurrences': 4, 'lines': 3, 'files': 2}
    assert data['scopes']['csv_only']['阿卡丽'] == canon['values']['阿卡丽']
    # 全部跟踪文件口径多出 md 的 3 处，证明 canonical 不是它
    assert data['scopes']['git_tracked_all']['阿卡丽']['occurrences'] == 7
    assert '60' in canon['deprecated']


def test_doc_states_canonical_definition():
    text = open(DOC, encoding='utf-8').read()
    assert 'git 跟踪的 *.csv 文件' in text
    assert '51 处 / 39 行 / 17 文件' in text
    assert '60' in text and '不再使用' in text


@pytest.mark.skipif(not os.path.exists(STATE), reason='state/ 不入公开仓，实测值只在 live 工作副本核对')
def test_live_canonical_values():
    data = json.load(open(STATE, encoding='utf-8'))
    assert data['canonical']['values']['阿卡丽'] == {'occurrences': 51, 'lines': 39, 'files': 17}
    assert data['canonical']['values']['阿卡莉'] == {'occurrences': 0, 'lines': 0, 'files': 0}
