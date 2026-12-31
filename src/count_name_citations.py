# -*- coding: utf-8 -*-
"""引用面口径复核（只读）：把「某个名称在仓内出现多少处」按显式口径分别计数。

背景：docs/naming_checks.md §3 原写「阿卡丽 60 处、阿卡莉 0 处」，但未记录计数口径，
事后无法复现。本脚本把可定义的口径全部列出来，分别给出现次数 / 命中行数 / 命中文件数。

D60 裁定（唯一口径）：引用计数只认 `csv_only` =「git 跟踪的 *.csv 文件」，
阿卡丽 51 处 / 39 行 / 17 文件；历史「60 处」无来源，不再使用。
脚本把该口径写成输出里的 canonical 块并显式打印，其余口径只作对照。

口径一律基于 git 已跟踪文件（git ls-files，排除 state/ 与 logs/ 生成物），因此可被任何人复算。
注意：docs/ 与「含 docs」的口径会把登记本文自身算进去，数字随文档增长而上升；
canonical 口径只看 *.csv，不含 docs/ 与 state/，不受文档增补影响。

用法：
    python3 src/count_name_citations.py                  # 默认计数 阿卡丽 / 阿卡莉
    python3 src/count_name_citations.py 塔莉垭 塔莉娅
输出：state/citation_count.json
"""
import datetime
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'state', 'citation_count.json')

# D60：唯一口径。改这里等于改口径，必须同时改 docs/naming_checks.md §7 与 D60 登记。
CANONICAL_SCOPE = 'csv_only'
CANONICAL_DEFINITION = 'git 跟踪的 *.csv 文件'
DEPRECATED = '历史「60 处」无来源，不再使用（D60）'


def tracked():
    out = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True)
    # state/ 与 logs/ 是生成物（本脚本自己的输出也在里面），算进引用面会自我放大
    return [p for p in out.stdout.splitlines()
            if os.path.isfile(os.path.join(ROOT, p)) and not p.startswith(('state/', 'logs/'))]


def scopes(files):
    def under(*prefixes):
        return [p for p in files if p.startswith(prefixes)]

    return [
        ('git_tracked_all', files),
        ('excl_raw', [p for p in files if not p.startswith('raw/')]),
        ('html_only', [p for p in files if p.endswith('.html')]),
        ('reports', under('reports/')),
        ('reports+deliverables', [p for p in files if p.startswith(('reports/', 'store/rules/deliverables/'))]),
        ('docs', under('docs/')),
        ('store', under('store/')),
        ('store_dim+dim_v2', [p for p in files if p.startswith(('store/dim/', 'store/dim_v2/'))]),
        ('csv_only', [p for p in files if p.endswith('.csv')]),
        ('docs+src+tests+reports', [p for p in files if p.startswith(('docs/', 'src/', 'tests/', 'reports/'))]),
    ]


def count(paths, needle):
    occ = lines = hits = 0
    for rel in paths:
        try:
            text = open(os.path.join(ROOT, rel), encoding='utf-8').read()
        except (OSError, UnicodeDecodeError):
            continue
        c = text.count(needle)
        if not c:
            continue
        occ += c
        lines += sum(1 for x in text.splitlines() if needle in x)
        hits += 1
    return {'occurrences': occ, 'lines': lines, 'files': hits}


def main():
    needles = sys.argv[1:] or ['阿卡丽', '阿卡莉']
    files = tracked()
    groups = scopes(files)
    out = {
        'probe': 'citation_count',
        'generated_at': datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds'),
        'readonly': True,
        'source': 'git ls-files（%d 个已跟踪文件）' % len(files),
        'needles': needles,
        'canonical': {'scope': CANONICAL_SCOPE, 'definition': CANONICAL_DEFINITION,
                      'deprecated': DEPRECATED, 'values': {}},
        'scopes': {},
    }
    for name, paths in groups:
        out['scopes'][name] = {n: count(paths, n) for n in needles}
    for n in needles:
        out['canonical']['values'][n] = out['scopes'][CANONICAL_SCOPE][n]
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    head = '%-26s' % 'scope' + ''.join('%-28s' % n for n in needles)
    print(head)
    for name, _ in groups:
        row = '%-26s' % name
        for n in needles:
            c = out['scopes'][name][n]
            row += '%-28s' % ('%d 处 / %d 行 / %d 文件' % (c['occurrences'], c['lines'], c['files']))
        print(row)
    print('CANONICAL %s = %s | %s' % (
        CANONICAL_DEFINITION, CANONICAL_SCOPE,
        ', '.join('%s %d 处 / %d 行 / %d 文件' % (n, v['occurrences'], v['lines'], v['files'])
                  for n, v in out['canonical']['values'].items())))
    print('DEPRECATED %s' % DEPRECATED)
    print('-> ' + os.path.relpath(OUT, ROOT))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
