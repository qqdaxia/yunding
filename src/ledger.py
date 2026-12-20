"""数据版本账本：记录每次管线跑用的是哪批数据、算出什么结论。

DVC 在本环境装不上（依赖需编译），这里做等价的最小实现：
dataset_hash = 快照 CSV + wiki 表 + 评估结果 的路径与内容哈希；
连续两次数据完全相同则不新增条目。
"""
import hashlib, json, os, glob, datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
LEDGER = os.path.join(ROOT, 'state', 'ledger.jsonl')


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def main():
    pats = ['store/snapshots/*/*.csv', 'store/wiki/*.csv', 'eval/metrics.json', 'store/official/*.csv']
    files = sorted({p for pat in pats for p in glob.glob(os.path.join(ROOT, pat))})
    hh = hashlib.sha256()
    for p in files:
        hh.update(os.path.relpath(p, ROOT).encode()); hh.update(sha(p).encode())
    digest = hh.hexdigest()
    metrics = json.load(open(os.path.join(ROOT, 'eval', 'metrics.json'), encoding='utf-8'))
    mv = json.load(open(os.path.join(ROOT, 'store', 'official', '_meta.json'), encoding='utf-8')) if os.path.exists(
        os.path.join(ROOT, 'store', 'official', '_meta.json')) else {}
    _vp = os.path.join(ROOT, 'eval', 'verdict.json')
    _vj = json.load(open(_vp, encoding='utf-8')) if os.path.exists(_vp) else {}
    _verdict = _vj.get('verdict') or _vj.get('result') or metrics.get('verdict')
    entry = {
        'at': datetime.datetime.now().isoformat(timespec='seconds'),
        'dataset_hash': digest[:16],
        'files': len(files),
        'result_hash': metrics.get('result_hash', '')[:16],
        'verdict': _verdict,
        'official_version': mv.get('version'),
    }
    prev = None
    if os.path.exists(LEDGER):
        lines = [l for l in open(LEDGER, encoding='utf-8') if l.strip()]
        if lines:
            prev = json.loads(lines[-1])
    if prev and prev.get('dataset_hash') == entry['dataset_hash'] and prev.get('result_hash') == entry['result_hash']:
        print('LEDGER_SAME', entry['dataset_hash'], entry['result_hash'])
        return
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    print('LEDGER_APPEND', entry['dataset_hash'], entry['result_hash'], 'files', entry['files'])


if __name__ == '__main__':
    main()
