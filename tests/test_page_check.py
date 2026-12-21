import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import page_check

def make(tmp, pages, n=8059):
    (tmp / 'eval').mkdir()
    (tmp / 'reports').mkdir()
    (tmp / 'eval/verdict.json').write_text(json.dumps({'gates': {'G0_single_patch': {'n_in_slice': n}}}))
    for name, body in pages.items():
        (tmp / 'reports' / name).write_text(body)

def test_pass_when_all_pages_show_main_n(tmp_path):
    make(tmp_path, {n: f'<p>主口径 {8059}</p>' for n in page_check.PAGES})
    n, bad = page_check.check(tmp_path)
    assert n == 8059 and bad == []

def test_fail_on_stale_page(tmp_path):
    pages = {n: '<p>8059</p>' for n in page_check.PAGES}
    pages['quality.html'] = '<p>7912</p>'
    make(tmp_path, pages)
    n, bad = page_check.check(tmp_path)
    assert n == 8059 and len(bad) == 1 and bad[0].startswith('quality.html:no_main_n')

def test_fail_on_missing_page(tmp_path):
    pages = {n: '<p>8059</p>' for n in page_check.PAGES if n != 'portal.html'}
    make(tmp_path, pages)
    n, bad = page_check.check(tmp_path)
    assert bad == ['portal.html:missing']

def test_thousands_separator_accepted(tmp_path):
    pages = {n: '<p>8,059</p>' for n in page_check.PAGES}
    make(tmp_path, pages)
    n, bad = page_check.check(tmp_path)
    assert bad == []
