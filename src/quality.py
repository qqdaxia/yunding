"""数据质量页：把快照校验、隔离项、评估门禁、账本汇到一页。"""
import glob, json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
R = os.path.join(ROOT, 'reports')


def load(p, default=None):
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else default


def main():
    vp = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*', 'validation.json')))
    v = load(vp[-1], {}) if vp else {}
    q = load(os.path.join(ROOT, 'store', 'wiki', 'quarantine.json'), {'rows': []})
    m = load(os.path.join(ROOT, 'eval', 'metrics.json'), {})
    led = []
    lp = os.path.join(ROOT, 'state', 'ledger.jsonl')
    if os.path.exists(lp):
        led = [json.loads(x) for x in open(lp, encoding='utf-8') if x.strip()][-1:]
    fp = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*', 'filter.json')))
    fr = load(fp[-1], {}) if fp else {}
    rows = []
    try:
        import patch_dist
        pd = patch_dist.distribution()
        tot = sum(pd.values()) or 1
        rows.append(('F_patch_mix', 'warn' if len([k for k in pd if k != 'before']) > 1 else 'pass',
                     'CST 口径：' + ', '.join('%s %d (%.1f%%)' % (k, v, 100 * v / tot) for k, v in sorted(pd.items()))))
        pr = patch_dist.distribution_pt_reference()
        ptot = sum(pr.values()) or 1
        rows.append(('F_patch_mix_PT_参照', 'ref',
                     'PT 日历仅作历史参照，不可用于口径：' + ', '.join(
                         '%s %d (%.1f%%)' % (k, v, 100 * v / ptot) for k, v in sorted(pr.items()))))
    except Exception as e:
        rows.append(('F_patch_mix', 'warn', str(e)[:60]))
    if fr:
        drops = {k: c for k, c in (fr.get('dropped') or {}).items() if c}
        rows.append(('F_raw_filter', 'pass' if fr.get('kept') else 'fail',
                     'raw %s -> kept %s; dropped %s' % (fr.get('raw'), fr.get('kept'), drops or 'none')))
    for k, (st, detail) in (v.get('checks') or {}).items():
        # LK-01：质量页只展示中文口径名，避免把终局字段名暴露成页面列
        label = 'C10_淘汰时点' if k == 'C10_time_eliminated' else k
        rows.append((label, st, json.dumps(detail, ensure_ascii=False)[:90]))
    gates = m.get('gates') or {}
    for k, g in gates.items():
        st = g.get('status', '') if isinstance(g, dict) else ''
        rows.append((k, st, json.dumps(g, ensure_ascii=False)[:110]))
    color = {'pass': '#1e6b3a', 'warn': '#8a5200', 'fail': '#8a1c14', 'ref': '#666'}
    body = ''.join('<tr><td>%s</td><td style="color:%s">%s</td><td>%s</td></tr>' % (
        k, color.get(st, '#333'), st, d.replace('<', '&lt;')) for k, st, d in rows)
    from collections import Counter
    qc = Counter(r.get('name') for r in q.get('rows', []))
    qrows = ''.join('<li>%s × %d（%s）</li>' % (n, c, (q.get('reason') or '')[:80]) for n, c in qc.items())
    ls = led[0] if led else {}
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>数据质量</title>
<style>body{{font-family:-apple-system,"PingFang SC",sans-serif;max-width:900px;margin:24px auto;line-height:1.8;padding:0 16px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{border-bottom:1px solid #eee;padding:5px 8px;text-align:left}}
th{{background:#fafafa}}code{{background:#f4f4f4;padding:1px 4px}}</style></head><body>
<h1>数据质量 · {v.get('snapshot', '')}</h1>
<p>对局 {v.get('matches', 0)}，参与 {v.get('participants', 0)}，单位 {v.get('units', 0)}，羁绊 {v.get('traits', 0)}。状态 <b>{v.get('status', '')}</b>。</p>
<p style="font-size:12px;color:#666">patch 口径：按 CST（UTC+8）时间戳判定，19.2 起点 2026-12-16 05:00 CST；F_patch_mix 按 CST 计数，PT_参照 行仅作对照、不可用于口径。</p>
<table><tr><th>检查项</th><th>状态</th><th>明细</th></tr>{body}</table>
<h2>隔离项</h2><ul>{qrows or '<li>无</li>'}</ul>
<h2>账本</h2><p>数据指纹 <code>{ls.get('dataset_hash', '')}</code>，结果哈希 <code>{ls.get('result_hash', '')}</code>，判级 {ls.get('verdict', '')}，版本 {ls.get('official_version', '')}。</p>
<p style="font-size:12px;color:#666">warn 表示不阻断但需注意：C5 强化字段当前全空，是数据源断供，不是抓取失败。</p>
</body></html>"""
    open(os.path.join(R, 'quality.html'), 'w', encoding='utf-8').write(html)
    print('quality rows', len(rows), 'bytes', len(html))


if __name__ == '__main__':
    main()
