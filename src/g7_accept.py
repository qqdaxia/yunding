#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""G7 切片感知基线正式 accept 入口（GAP-06 / 契约 C-17）。

职责（fail-closed）：
  - 读 state/g7_baseline.next.json（默认）并校验字段齐全、reason 非空、deviations 为 list；
  - 校验 next.slice_sha256 与当前 eval/slice.json 的 sha256 一致，不一致拒绝覆盖；
  - 写入正式基线并附 accepted_by / accepted_at / accepted_note 留痕；
  - 成功后删除 next；任何失败都不改写正式基线、不删除 next。

用法：
  python3 src/g7_accept.py --from state/g7_baseline.next.json \
      --by DATA --note "一句话说明" [--root <隔离根>]
退出码：0 成功；2 失败（错误码见输出）。
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CST = datetime.timezone(datetime.timedelta(hours=8))
REQUIRED = ('slice_sha256', 'result_hash', 'recorded_at', 'reason', 'deviations')


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def accept(root=ROOT, from_path='state/g7_baseline.next.json',
           baseline_path='state/g7_baseline.json', by=None, note=None, reason=None):
    """执行 accept；返回 (baseline_dict, error_code)。失败时 baseline_dict 为 None。"""
    if not by or not str(by).strip():
        return None, 'missing_by'
    if not note or not str(note).strip():
        return None, 'missing_note'
    if reason is not None and not str(reason).strip():
        return None, 'reason_empty'
    src = from_path if os.path.isabs(from_path) else os.path.join(root, from_path)
    dst = baseline_path if os.path.isabs(baseline_path) else os.path.join(root, baseline_path)
    if not os.path.exists(src):
        return None, 'next_missing %s' % from_path
    try:
        with open(src, encoding='utf-8') as f:
            nxt = json.load(f)
    except Exception as e:
        return None, 'next_unreadable %s' % e
    if not isinstance(nxt, dict):
        return None, 'next_not_object'
    missing = [k for k in REQUIRED if k not in nxt]
    if missing:
        return None, 'next_incomplete missing=%s' % ','.join(missing)
    if not str(nxt.get('reason') or '').strip():
        return None, 'next_reason_empty'
    if not isinstance(nxt.get('deviations'), list):
        return None, 'next_deviations_invalid'
    sl = os.path.join(root, 'eval', 'slice.json')
    if not os.path.exists(sl):
        return None, 'slice_missing'
    cur_sha = _sha256(sl)
    if nxt.get('slice_sha256') != cur_sha:
        return None, 'slice_mismatch next=%s current=%s' % (
            str(nxt.get('slice_sha256') or '')[:16], cur_sha[:16])
    out = dict(nxt)
    if reason is not None:
        out['reason'] = str(reason).strip()
    out['accepted_by'] = str(by).strip()
    out['accepted_at'] = datetime.datetime.now(CST).isoformat(timespec='seconds')
    out['accepted_note'] = str(note).strip()
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        os.replace(tmp, dst)
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        return None, 'baseline_write_failed %s' % e
    os.remove(src)
    return out, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--from', dest='from_path', default='state/g7_baseline.next.json')
    ap.add_argument('--baseline', default='state/g7_baseline.json')
    ap.add_argument('--by', default=None, help='accept 署名人/代号（必填）')
    ap.add_argument('--note', default=None, help='一句话 accept 说明（必填）')
    ap.add_argument('--reason', default=None, help='可选：覆盖基线 reason（默认沿用 next）')
    a = ap.parse_args(argv)
    out, err = accept(root=os.path.abspath(a.root), from_path=a.from_path,
                      baseline_path=a.baseline, by=a.by, note=a.note, reason=a.reason)
    if err:
        print('G7_ACCEPT_FAIL %s' % err)
        return 2
    print('G7_ACCEPT_OK by=%s accepted_at=%s slice=%s'
          % (out['accepted_by'], out['accepted_at'], out['slice_sha256'][:16]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
