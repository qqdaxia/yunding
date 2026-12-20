"""合并后的硬过滤：只留 queue=1100、set=19、8 人整局。主 raw 原子写 + 合并租约。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = os.path.join(ROOT, 'raw', 'matches.json')


def ok(d):
    i = d.get('info') or {}
    return i.get('queue_id') == 1100 and i.get('tft_set_number') == 19 and len(i.get('participants') or []) == 8


def main():
    lock = rp.FileLock(rp.merge_lock_path(os.path.join(ROOT, 'state')), wait_sec=0, role='filter_raw')
    try:
        with lock:
            ms = json.load(open(P, encoding='utf-8'))
            keep = [d for d in ms if ok(d)]
            drop = len(ms) - len(keep)
            rp.atomic_write_bytes(P, json.dumps(keep).encode('utf-8'))
            print('filter_raw', len(ms), '->', len(keep), 'dropped', drop)
    except rp.LockBusyError as e:
        print('MERGE_LOCK_BUSY %s' % e, flush=True)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
