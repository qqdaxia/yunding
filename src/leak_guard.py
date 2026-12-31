# -*- coding: utf-8 -*-
"""LK-01 / D52 fail-closed 守卫：predictive/exposure 产物禁止出现 last_round 及同义泄漏字段。

背景：match-v1 的 units 是淘汰瞬间终端棋盘，last_round / time_eliminated / elim_ratio
属赛后/终局字段，赛前不可得。M1 判级 MECHANISM_ONLY、predictive_use=prohibited；
任何预测或对外暴露产物一旦把这类字段当作特征/输出列，必须直接失败并给出错误码。

产物分类（写死）：
  - predictive：模型指标与预测表（state/model_v2*/metrics.json、tables.md）；
  - exposure：对外发布页与评估导出（reports/*.html、reports/*.md、eval/*.json，
    其中 reports/deviations.html 为偏差治理登记、允许在证据叙述中引用字段名，单列不扫）；
  - posthoc：state/model_v2*/leak_probe_posthoc.json 等显式标注 posthoc_diagnostic_only
    的泄漏探针，不属于 predictive/exposure，不在此守卫范围。

错误码：LK01_LEAK_FIELD_FORBIDDEN（命中字段/未读产物均 fail-closed）。
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

ERROR_CODE = 'LK01_LEAK_FIELD_FORBIDDEN'

# 直接字段名 + 同义别名（键归一化后比较，大小写/下划线/连字符不敏感）
LEAK_FIELDS = (
    'last_round', 'time_eliminated', 'elim_ratio',
    'lastRound', 'timeEliminated', 'elimination_round', 'elimination_time',
    'survival_round', 'survival_time', 'round_eliminated', 'eliminated_at',
    'death_round', 'death_time',
)
LEAK_NORMALIZED = {re.sub(r'[^a-z0-9]', '', f.lower()) for f in LEAK_FIELDS}
# 文本扫描：英文标识符（带词界），避免命中普通英文/中文散文
LEAK_RE = re.compile(
    r'(?i)(?<![a-z0-9])(last[_\s-]?round|time[_\s-]?eliminated|elim[_\s-]?ratio|'
    r'elimination[_\s-]?(?:round|time)|survival[_\s-]?(?:round|time)|'
    r'round[_\s-]?eliminated|eliminated[_\s-]?at|death[_\s-]?(?:round|time))(?![a-z0-9])'
)

# 偏差治理登记页：证据原文需要引用字段名，不属对外数据暴露产物
GOVERNANCE_PAGES = {'reports/deviations.html'}


def _norm_key(k):
    return re.sub(r'[^a-z0-9]', '', str(k).lower())


def _scan_json(obj, path='$'):
    """递归扫描 JSON：键名归一化命中或字符串值含泄漏字段 token 均报错。"""
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _norm_key(k) in LEAK_NORMALIZED:
                hits.append({'json_path': '%s.%s' % (path, k), 'field': str(k), 'line': None})
            hits.extend(_scan_json(v, '%s.%s' % (path, k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_scan_json(v, '%s[%d]' % (path, i)))
    elif isinstance(obj, str):
        m = LEAK_RE.search(obj)
        if m:
            hits.append({'json_path': path, 'field': m.group(0), 'line': None})
    return hits


def scan_file(path, kind):
    """扫描单个产物，返回命中列表 [{path, kind, field, line, json_path?}]；解析失败抛 ValueError。"""
    with open(path, encoding='utf-8', errors='strict') as f:
        text = f.read()
    hits = []
    if path.endswith('.json'):
        try:
            data = json.loads(text)
        except Exception as e:
            raise ValueError('unreadable json: %s' % e)
        for h in _scan_json(data):
            h.update({'path': path, 'kind': kind})
            hits.append(h)
    else:
        for i, line in enumerate(text.splitlines(), 1):
            for m in LEAK_RE.finditer(line):
                hits.append({'path': path, 'kind': kind, 'field': m.group(0),
                             'line': i, 'json_path': None})
    return hits


def predictive_artifacts(root):
    out = []
    for pat in ('state/model_v2*/metrics.json', 'state/model_v2*/tables.md'):
        out.extend(glob.glob(os.path.join(root, pat)))
    return sorted(set(out))


def exposure_artifacts(root):
    out = []
    for pat in ('reports/*.html', 'reports/*.md', 'eval/*.json'):
        for p in glob.glob(os.path.join(root, pat)):
            rel = os.path.relpath(p, root).replace(os.sep, '/')
            if rel in GOVERNANCE_PAGES:
                continue
            out.append(p)
    return sorted(set(out))


def check(root=ROOT):
    """扫描现有 predictive/exposure 产物。命中或产物不可读即失败（fail-closed）。

    返回 (fails, oks)；fails 每项以错误码 LK01_LEAK_FIELD_FORBIDDEN 开头。
    """
    fails, oks = [], []
    targets = [(p, 'predictive') for p in predictive_artifacts(root)]
    targets += [(p, 'exposure') for p in exposure_artifacts(root)]
    for p, kind in targets:
        rel = os.path.relpath(p, root).replace(os.sep, '/')
        try:
            hits = scan_file(p, kind)
        except Exception as e:
            fails.append('%s unreadable kind=%s path=%s err=%s' % (ERROR_CODE, kind, rel, e))
            continue
        for h in hits:
            loc = ('line=%d' % h['line']) if h.get('line') else ('json_path=%s' % h.get('json_path'))
            fails.append('%s kind=%s path=%s field=%s %s' % (
                ERROR_CODE, kind, rel, h['field'], loc))
    if not fails:
        oks.append('leak_guard %d artifacts clean (predictive+exposure, excluding %s)' % (
            len(targets), ','.join(sorted(GOVERNANCE_PAGES))))
    return fails, oks


def main():
    fails, oks = check(ROOT)
    if fails:
        print('LEAK_GUARD_FAIL', ' | '.join(fails))
        sys.exit(1)
    print('LEAK_GUARD_PASS', ' | '.join(oks))
    return 0


if __name__ == '__main__':
    sys.exit(main())
