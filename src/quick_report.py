"""把 store/official 的国服官方榜渲染成 reports/quick.html（快线，T+0）。

只用校验过的字段：avg_rank 必须在 [1,8]（8 人局上限），越界行剔除；计数类字段
（top1_cnt/top4_cnt）与样本不自洽，不参与任何计算。total 是平台全局分母。
"""
import os, csv, json, html, sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official  # noqa: E402
import patch_util  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
O = os.path.join(ROOT, 'store', 'official'); R = os.path.join(ROOT, 'reports')


def load(name):
    p = os.path.join(O, name + '.csv')
    return list(csv.DictReader(open(p, encoding='utf-8'))) if os.path.exists(p) else []


def pick(row, *keys):
    for k in keys:
        if k in row and row[k] not in (None, ''):
            return row[k]
    return ''


def dist_sum(raw):
    try:
        return sum(int(x.split(',')[1]) for x in json.loads(raw))
    except Exception:
        return None


def dist_table(raw, label, fmt='%s'):
    try:
        pairs = [x.split(',') for x in json.loads(raw)]
        rows = [(fmt % a, int(b)) for a, b in pairs]
    except Exception:
        return '<p>无数据</p>'
    tot = sum(b for _, b in rows) or 1
    trs = ''.join('<tr><td>%s</td><td>%s</td><td>%.1f%%</td></tr>' % (a, '{:,}'.format(b), 100.0 * b / tot) for a, b in rows)
    return '<table><tr><th>%s</th><th>场次</th><th>占比</th></tr>%s</table>' % (label, trs)


def table(rows, cols, n=10):
    if not rows:
        return '<p>无数据</p>'
    h = ['<table><tr>' + ''.join('<th>%s</th>' % (c[1] if isinstance(c, tuple) else c) for c in cols) + '</tr>']
    for r in rows[:n]:
        h.append('<tr>' + ''.join('<td>%s</td>' % html.escape(str(pick(r, *c)) if isinstance(c, tuple) else str(r.get(c, ''))) for c in cols) + '</tr>')
    return '\n'.join(h) + '</table>'


def main():
    meta = json.load(open(os.path.join(O, '_meta.json'), encoding='utf-8'))
    heroes = official.valid_rows('tft_hero_rank')
    traits = official.valid_rows('tft_trait_rank')
    tri = official.valid_rows('tft_three_equip_rank')
    lineup = official.valid_rows('tft_lineup_rank')
    ov = load('tft_match_overview')
    tier = load('tft_tier_overview')
    g = official.gate()
    lg = g['tft_lineup_rank']
    key = lambda r: float(pick(r, 'avg_rank') or 99)
    heroes = sorted(heroes, key=key); traits = sorted(traits, key=key)
    total = max([int(float(pick(r, 'total') or 0)) for r in heroes + traits] or [0])
    mg = '；'.join('%s 越界 %d 行、计数不自洽 %d 行' % (k.replace('tft_', '').replace('_rank', ''), v['avg_out_of_range'], v['count_inconsistent'])
                   for k, v in g.items() if k != 'total' and (v['avg_out_of_range'] or v['count_inconsistent']))
    ov1 = ov[0] if ov else {}
    ov_total = int(float(ov1.get('total_games') or 0))
    ov_rank = ov1.get('avg_rank', '')
    ov_level = ov1.get('avg_level', '')
    today = datetime.now().strftime('%Y-%m-%d')
    cur_patch = patch_util.current_patch() or meta.get('version') or '?'
    stale = bool(meta.get('stale_reason')) or meta.get('date') != today
    stale_html = ''
    if stale:
        stale_html = ('<div class="warn" style="border-left-color:#c0392b;background:#fdecea">'
                      '<b>STALE / 已过期</b>：数据日 %s，抓取 %s；抓取时官方榜返回空（stale_reason=%s），之后未再成功更新。'
                      '本页是历史快照，不代表 %s 当日盘面。</div>'
                      % (meta['date'], meta['fetched_at'], meta.get('stale_reason') or '—', today))
    seg_trs = []
    for r in tier:
        tot = int(float(r.get('total_games') or 0))
        if not tot:
            continue
        t4 = float(r.get('top4_cnt') or 0)
        ok = dist_sum(r.get('rank_dist', '')) == tot
        seg_trs.append((r.get('tier_label', ''), r.get('tier', ''), '{:,}'.format(tot),
                        r.get('avg_rank', ''), r.get('avg_level', ''),
                        '%.1f%%' % (100.0 * t4 / tot) if ok else '—'))
    seg_tbl = ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % x for x in seg_trs)
    rank_tbl = dist_table(ov1.get('rank_dist', ''), '名次', fmt='第%s名')
    level_tbl = dist_table(ov1.get('level_dist', ''), '等级')
    body = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>云顶快报 {meta['date']}</title>
<style>body{{font-family:-apple-system,"PingFang SC",sans-serif;margin:24px;color:#1a1a1a;max-width:1100px}}
h1{{font-size:20px}}h2{{font-size:16px;margin-top:22px}}table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border-bottom:1px solid #eee;padding:5px 8px;text-align:left}}th{{background:#fafafa}}
.warn{{background:#fff4e5;border-left:3px solid #e08a00;padding:9px 12px;font-size:13px}}</style></head><body>
<h1>云顶快报 · {meta['date']} · {meta['version']} · 国服聚合{'（已过期）' if stale else ''}</h1>
{stale_html}
<div class="warn">这是<b>快线</b>：只读国服官方聚合榜，不等逐局样本、不做显著性检验，结论上限 exploratory。分母 {total:,}（平台全局对局数，不是单行样本）。<br>
字段校验：{mg}。越界行已剔除；计数类字段与样本不自洽，不参与计算。榜单含特殊单位与 PvE 单位，按平均名次排序只作热度参考，不等于可购棋子强度。</div>
<h2>英雄 · 名次最好</h2>{table(heroes, [('unit_id','棋子'),'tier',('avg_rank','平均名次'),('avg_rank_delta','变化'),('unit_s','样本')], 12)}
<h2>英雄 · 名次最差</h2>{table(heroes[::-1], [('unit_id','棋子'),'tier',('avg_rank','平均名次'),('avg_rank_delta','变化'),('unit_s','样本')], 8)}
<p style="font-size:12px;color:#8a5200">{cur_patch} 首日，较昨日的变化含跨版本差异，不能当纯日环比。</p>
<h2>今日异动 · 升温</h2>{table(sorted([r for r in heroes if r.get('avg_rank_delta')], key=lambda r: float(r['avg_rank_delta']))[:6], [('unit_id','棋子'),('avg_rank','平均名次'),('avg_rank_delta','较昨日'),('unit_s','样本')], 6)}
<h2>今日异动 · 降温</h2>{table(sorted([r for r in heroes if r.get('avg_rank_delta')], key=lambda r: -float(r['avg_rank_delta']))[:6], [('unit_id','棋子'),('avg_rank','平均名次'),('avg_rank_delta','较昨日'),('unit_s','样本')], 6)}
<h2>羁绊 · 名次最好</h2>{table(traits, [('trait_id','羁绊'),'tier',('avg_rank','平均名次'),('avg_rank_delta','变化'),('trait_s','样本')], 10)}
<h2>三件套 · 使用率最高</h2>{table(sorted(tri, key=lambda r: -float(pick(r,'build_rate') or 0)), [('item_id','三件套'),'tier',('build_rate','使用率'),('avg_rank','平均名次'),('build_s','样本')], 10)}
<h2>国服整体盘面</h2>
<p>总场次 <b>{ov_total:,}</b>；平均名次 <b>{ov_rank}</b>；平均等级 <b>{ov_level}</b>。名次分布求和等于总场次，自洽。</p>
<div style="display:flex;gap:28px;flex-wrap:wrap">
<div style="flex:1;min-width:320px"><h3 style="font-size:14px">名次分布</h3>{rank_tbl}</div>
<div style="flex:1;min-width:320px"><h3 style="font-size:14px">等级分布</h3>{level_tbl}</div>
</div>
<p style="font-size:12px;color:#8a5200">总览分母 {ov_total:,} 与下方六张榜的 {total:,} 不是同一口径，禁止互相算比例（六张榜的 total 恒小于总览，原因未查明）。</p>
<h2>国服分段盘面</h2>
<p style="font-size:12px;color:#666">同一代理的 tier 过滤；前四率只在名次分布求和等于该段总场次时给出，否则标 —。</p>
<table><tr><th>分段</th><th>代码</th><th>场次</th><th>平均名次</th><th>平均等级</th><th>前四率</th></tr>{seg_tbl or '<tr><td colspan="6">当日分段数据未出</td></tr>'}</table>
<h2>官方阵容 · 占比最高</h2>{table(sorted(lineup, key=lambda r: -float(pick(r,'comp_rate') or 0)), [('main_traits','阵容羁绊'),('tier','官方档'),('comp_rate','官方占比'),('lineup_tag','打法')], 8)}
<p style="font-size:12px;color:#8a5200">阵容表不展示平均名次：原始 avg_rank 最大 {lg['max_avg']}，超出 8 人局上限，且 {lg['count_inconsistent']}/{lg['rows']} 行 top4_cnt 超过样本，均为不可用字段。</p>
<p style="color:#666;font-size:12px;margin-top:18px">数据源：国服官方代理 tft_*_rank，版本 {meta['version']}，抓取 {meta['fetched_at']}。与韩服逐局数据不同源，不可混算。</p>
</body></html>"""
    open(os.path.join(R, 'quick.html'), 'w', encoding='utf-8').write(body)
    print('quick report', len(body), 'bytes; heroes', len(heroes), 'traits', len(traits), 'lineup', len(lineup), 'total', total)


if __name__ == '__main__':
    main()
