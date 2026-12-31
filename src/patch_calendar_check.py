# -*- coding: utf-8 -*-
"""补丁日历 T0 来源校验（fail-closed，GAP-03 / 契约 C-03）。

每条 patch_calendar_ts 必须有来源字段：source_url / source_sha256 /
first_match_ts / verified_by / verified_at：
  1) 缺字段 → T0_SOURCE_MISSING（退出 2）；
  2) |first_match_ts - start_cst| > 24h 采集窗口 → T0_SUSPECT；
  3) first_match_ts < start_cst → T0_TOO_LATE。
历史 left_censored 条目跳过 2)/3) 的数值对齐（仍要求来源字段齐全）。
24h 只是采集窗口，不是统计阈值/判级阈值。
"""
import datetime
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CST = datetime.timezone(datetime.timedelta(hours=8))
COLLECTION_WINDOW_HOURS = 24
REQUIRED_FIELDS = ('source_url', 'source_sha256', 'first_match_ts', 'verified_by', 'verified_at')


def _cfg(root=ROOT, cfg=None):
    if cfg is not None:
        return cfg
    p = os.path.join(root, 'config.json')
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}


def _parse_dt(s):
    if isinstance(s, datetime.datetime):
        return s if s.tzinfo else s.replace(tzinfo=CST)
    s = (s or '').strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def check_detail(root=ROOT, cfg=None):
    """返回 (per_patch_failures, all_failures)；两者均为按 patch 分组的错误码字符串。"""
    cfg = _cfg(root, cfg)
    per = {}
    entries = cfg.get('patch_calendar_ts') or []
    if not entries:
        per['*'] = ['T0_SOURCE_MISSING no_entries']
        return per, ['T0_SOURCE_MISSING no_entries']
    for e in entries:
        p = str(e.get('patch') or '?')
        fails = []
        start = _parse_dt(e.get('start_cst'))
        if not e.get('start_cst'):
            fails.append('T0_SOURCE_MISSING %s:start_cst' % p)
        elif start is None:
            fails.append('T0_SOURCE_INVALID %s:start_cst' % p)
        for f in REQUIRED_FIELDS:
            if f not in e:
                fails.append('T0_SOURCE_MISSING %s:%s' % (p, f))
            elif e.get(f) is None or str(e.get(f)).strip() == '':
                fails.append('T0_SOURCE_MISSING %s:%s' % (p, f))
        if fails or start is None:
            per[p] = fails
            continue
        if e.get('left_censored'):
            per[p] = []
            continue
        fm = _parse_dt(e.get('first_match_ts'))
        if fm is None:
            per[p] = ['T0_SOURCE_INVALID %s:first_match_ts' % p]
            continue
        if fm < start:
            fails.append('T0_TOO_LATE %s first_match=%s start=%s'
                         % (p, fm.isoformat(), start.isoformat()))
        elif (fm - start).total_seconds() > COLLECTION_WINDOW_HOURS * 3600:
            diff_h = (fm - start).total_seconds() / 3600.0
            fails.append('T0_SUSPECT %s first_match=%s start=%s diff_h=%.2f > %dh'
                         % (p, fm.isoformat(), start.isoformat(), diff_h, COLLECTION_WINDOW_HOURS))
        per[p] = fails
    all_fails = [x for p in per for x in per[p]]
    return per, all_fails


def check(root=ROOT, cfg=None):
    return check_detail(root=root, cfg=cfg)[1]


def main(argv=None):
    fails = check()
    if fails:
        for f in fails:
            print(f)
        print('T0_CHECK_FAIL %d' % len(fails))
        sys.exit(2)
    print('T0_CHECK_OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
