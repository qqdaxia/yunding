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
import argparse
import csv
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


def _patch_label(patch_id, game):
    pid = str(patch_id or '')
    prefix = str(game or '') + ':'
    return pid[len(prefix):] if pid.startswith(prefix) else pid


def _dim_calendar_rows(root, game):
    p = os.path.join(root, 'store', 'dim_v2', 'patch_calendar.csv')
    if not os.path.exists(p):
        return None
    with open(p, encoding='utf-8-sig', newline='') as f:
        return [r for r in csv.DictReader(f) if (r.get('game') or '') == game]


def check_calendar_sync(root=ROOT, cfg=None):
    """双源日历一致性（GAP-07 / 契约 C-02）：config.patch_calendar_ts 与 patch 维表。

    比对两边的 patch 集合与 start_date（config 的 start_cst 取 CST 日期）；
    config 若显式带 season_label/official_version 也一并比对；两边不得缺行。
    返回 CALENDAR_MISMATCH 失败码列表（空表示一致）。
    """
    cfg = _cfg(root, cfg)
    game = cfg.get('game', 'tft')
    entries = cfg.get('patch_calendar_ts')
    if not entries:
        return ['CALENDAR_MISMATCH config:missing_patch_calendar_ts']
    cfg_map = {}
    for e in entries:
        p = str(e.get('patch') or '').strip()
        if not p:
            return ['CALENDAR_MISMATCH config:empty_patch']
        start = _parse_dt(e.get('start_cst'))
        if start is None:
            return ['CALENDAR_MISMATCH config:%s bad_start_cst' % p]
        if p in cfg_map:
            return ['CALENDAR_MISMATCH config:duplicate_patch %s' % p]
        cfg_map[p] = {'start_date': start.date().isoformat(),
                      'season_label': e.get('season_label'),
                      'official_version': e.get('official_version')}
    dim_rows = _dim_calendar_rows(root, game)
    if dim_rows is None:
        return ['CALENDAR_MISMATCH dim:patch_calendar_missing']
    dim_map = {}
    fails = []
    for r in dim_rows:
        p = _patch_label(r.get('patch_id'), game)
        if not p:
            fails.append('CALENDAR_MISMATCH dim:empty_patch_id')
            continue
        if p in dim_map:
            fails.append('CALENDAR_MISMATCH dim:duplicate_patch %s' % p)
            continue
        sd = (r.get('start_date') or '').strip()
        if not sd:
            fails.append('CALENDAR_MISMATCH dim:%s missing_start_date' % p)
        for fld in ('season_label', 'official_version'):
            if not str(r.get(fld) or '').strip():
                fails.append('CALENDAR_MISMATCH dim:%s missing_%s' % (p, fld))
        dim_map[p] = {'start_date': sd,
                      'season_label': (r.get('season_label') or '').strip(),
                      'official_version': (r.get('official_version') or '').strip()}
    only_cfg = sorted(set(cfg_map) - set(dim_map))
    only_dim = sorted(set(dim_map) - set(cfg_map))
    for p in only_cfg:
        fails.append('CALENDAR_MISMATCH only_in_config %s' % p)
    for p in only_dim:
        fails.append('CALENDAR_MISMATCH only_in_dim %s' % p)
    for p in sorted(set(cfg_map) & set(dim_map)):
        c, d = cfg_map[p], dim_map[p]
        if c['start_date'] != d['start_date']:
            fails.append('CALENDAR_MISMATCH start_date %s config=%s dim=%s'
                         % (p, c['start_date'], d['start_date']))
        for fld in ('season_label', 'official_version'):
            if c.get(fld) and str(c[fld]).strip() != d[fld]:
                fails.append('CALENDAR_MISMATCH %s %s config=%s dim=%s'
                             % (p, fld, c[fld], d[fld]))
    return fails


def check_all(root=ROOT, cfg=None):
    return check(root=root, cfg=cfg) + check_calendar_sync(root=root, cfg=cfg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    a = ap.parse_args(argv)
    fails = check_all(root=os.path.abspath(a.root))
    if fails:
        for f in fails:
            print(f)
        print('CALENDAR_CHECK_FAIL %d' % len(fails))
        return 2
    print('T0_CHECK_OK CALENDAR_OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
