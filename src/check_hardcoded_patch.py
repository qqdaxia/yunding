#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布链路写死 patch 字面量扫描闸门（GAP-08 / 契约 C-09）。

扫描发布链路源文件里当前/历史 TFT patch 标签（来自 config.patch_calendar_ts）的
硬编码字面量；注释行（# 开头）不计。白名单（WHITELIST，形如 'rel:line'）外命中
即退出 2，防止切到 19.3 后仍把版本钉死在旧 patch。

用法：python3 src/check_hardcoded_patch.py [--root <根>]
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

TARGETS = (
    'src/collect_report.py', 'src/quick_report.py', 'src/portal.py', 'src/guide.py',
    'src/decision_guide_page.py', 'src/deviations_page.py', 'src/name_resolve.py',
    'src/lineup_model_check.py', 'src/model_v2.py', 'src/item_scores.py',
    'src/filter_raw.py', 'src/store.py',
)

# 确需固定历史版本的地方在此显式登记（'相对路径:行号'）；当前为 0 处
WHITELIST = set()


def _patch_labels(root):
    p = os.path.join(root, 'config.json')
    if not os.path.exists(p):
        return []
    cfg = json.load(open(p, encoding='utf-8'))
    game = cfg.get('game', 'tft')
    out = []
    for e in cfg.get('patch_calendar_ts') or []:
        if e.get('patch'):
            out.append(str(e['patch']))
    return sorted(set(out))


def scan(root):
    labels = _patch_labels(root)
    hits = []
    if not labels:
        return hits
    pat = re.compile(r'(?<![\d.])(?:%s)(?![\d.])'
                     % '|'.join(re.escape(x) for x in labels))
    for rel in TARGETS:
        p = os.path.join(root, rel)
        if not os.path.exists(p):
            continue
        for i, line in enumerate(open(p, encoding='utf-8', errors='ignore'), 1):
            if line.strip().startswith('#'):
                continue
            if pat.search(line):
                key = '%s:%d' % (rel, i)
                if key in WHITELIST:
                    continue
                hits.append((key, line.strip()[:120]))
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    hits = scan(root)
    if hits:
        per = {}
        for key, _ in hits:
            rel = key.split(':', 1)[0].split('/')[-1]
            per[rel] = per.get(rel, 0) + 1
        print('HARDCODED_PATCH_FAIL %d | %s'
              % (len(hits), ' '.join('%s=%d' % (k, v) for k, v in sorted(per.items()))))
        for key, line in hits[:10]:
            print('  %s  %s' % (key, line))
        return 2
    print('HARDCODED_PATCH_OK 0')
    return 0


if __name__ == '__main__':
    sys.exit(main())
