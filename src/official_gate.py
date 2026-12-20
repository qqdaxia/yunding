"""国服官方榜字段闸门：跑一遍校验并落 _gate.json，异常只提示不阻断（数据本身是外部的）。"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
g = official.gate()
out = os.path.join(ROOT, 'store', 'official', '_gate.json')
json.dump(g, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
bad = {k: v for k, v in g.items() if k != 'total' and (v['avg_out_of_range'] or v['count_inconsistent'])}
# 新鲜度：官方榜必须与今天同日期，否则标明过期（快报会误导）
import datetime
meta_p = os.path.join(ROOT, 'store', 'official', '_meta.json')
today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
try:
    md = json.load(open(meta_p, encoding='utf-8'))
    fresh = md.get('date') == today
    meta_note = 'date=%s version=%s' % (md.get('date'), md.get('version'))
except Exception as e:
    fresh = False
    meta_note = 'meta_unreadable %s' % e
for k, v in g.items():
    if k == 'total':
        continue
    print('%-20s rows=%-4d avg_out=%-3d count_bad=%-3d' % (k, v['rows'], v['avg_out_of_range'], v['count_inconsistent']))
print('OFFICIAL_GATE %s tables=%d flagged=%d total=%s fresh=%s %s' % (
    'WARN' if (bad or not fresh) else 'PASS', len(g) - 1, len(bad), int(g['total'] or 0), fresh, meta_note))
if not fresh:
    print('OFFICIAL_STALE 官方榜不是今天，页面会标过期', today)
