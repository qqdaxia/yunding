"""官方阵容库 -> reports/lineups.html。

只使用经过校验的字段：
- 官方档位 tier（S/A/B/C）-> 强度词；
- comp_rate（与 comp_s/total 自洽，三位小数四舍五入内）；
- 打法标签 lineup_tag。
avg_rank 与 top1/top4 计数在阵容表里不自洽（avg 最大 9.942 超出 8 人局上限；38/100 行
top4_cnt > comp_s），本页不展示、也不据此排序。
"""
import ast, csv, json, os, html

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'store', 'official', 'tft_lineup_rank.csv')
DIM = os.path.join(ROOT, 'store', 'dim', 'dim_tft_champion.csv')
OUT = os.path.join(ROOT, 'reports', 'lineups.html')
OFFICIAL = {'S': ('成型无敌', 'T0'), 'A': ('很强', 'T1'), 'B': ('能用', 'T2'), 'C': ('勉强', 'T3'), 'D': ('勉强', 'T3')}
ORDER = {'S': 0, 'A': 1, 'B': 2, 'C': 3, 'D': 4}

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official  # noqa: E402


def main():
    names = {}
    with open(DIM, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            names[r['unit_id']] = r['name_cn']
    items = {}
    ip = os.path.join(ROOT, 'store', 'wiki', 'tft_item_stats.csv')
    if os.path.exists(ip):
        for r in csv.DictReader(open(ip, encoding='utf-8')):
            items[r['item_id']] = r['name_cn']
    gate = official.summary('tft_lineup_rank')
    best = {}
    for r in official.load('tft_lineup_rank'):
        if not r['_ok_avg']:
            continue
        try:
            lineup = json.loads(r['lineup'].replace("'", '"'))
        except Exception:
            lineup = {}
        units = [names.get(u, u) for u in lineup.get('chess_ids', [])]
        core = lineup.get('main_c_chess_id', '') or r.get('main_c_chess_id', '')
        core = names.get(core, core)
        key = r['id']
        try:
            score = float(r['score'])
        except Exception:
            score = 99.0
        try:
            eq = [items.get(x, x.replace('DA_', '')) for x in ast.literal_eval(r.get('main_c_chess_equip') or '[]')]
        except Exception:
            eq = []
        cand = {
            'core': core, 'equip': ' + '.join(eq), 'units': '、'.join(units[:9]), 'tag': r.get('lineup_tag', ''),
            'rate': float(r['comp_rate']), 'official': r.get('tier', ''), 'score': score,
            'count_bad': not r['_ok_count'],
        }
        if key not in best or score < best[key]['score']:
            best[key] = cand
    rows = list(best.values())
    rows.sort(key=lambda x: (ORDER.get(x['official'], 9), -x['rate'], x['score']))
    rows = rows[:30]
    body = ''.join(
        '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%.1f%%</td></tr>'
        % (html.escape(b['core']), html.escape(OFFICIAL.get(b['official'], ('未定',))[0]),
           OFFICIAL.get(b['official'], ('未定', 'T3'))[1], b['official'], html.escape(b['tag']),
           html.escape(b['equip']), b['rate'] * 100)
        for b in rows)
    doc = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>国服官方阵容库 · 19.2</title>
<style>body{font-family:-apple-system,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;line-height:1.6}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid #eee;padding:6px 8px;text-align:left}
.note{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}</style>
<h1>国服官方阵容库 · 19.2</h1>
<div class="note">共 __ROWS__ 套（官方原表 __RAW__ 行，已按阵容签名去重；__OOR__ 行因平均名次越界剔除）。
按官方档位排序，同档按官方占比从高到低。<br>
数据是<b>国服聚合榜</b>，不是本项目逐局实测，不能当胜率用。</div>
<table><tr><th>主 C</th><th>强度</th><th>级</th><th>官方</th><th>打法标签</th><th>主 C 三件套</th><th>官方占比</th></tr>
__BODY__</table>
<div class="note"><b>每一列的来历</b>：强度由官方档位 S/A/B/C 直接映射（S 成型无敌、A 很强、B 能用、C 勉强）。
占比是官方 comp_rate，与 comp_s/975,941 自洽。<br>
<b>不展示平均名次</b>：该字段最大 __MAXAVG__，8 人局平均名次不可能超过 8，说明它不是名次；
表内另有 __BADCNT__/__RAW__ 行 top4_cnt 超过样本 comp_s，计数同样不可用。因此本页不给名次、不给前四率。</div>
<div class="note">官方 avg_rank 的原始取值范围 __MINAVG__–__MAXAVG__；total 字段在全部 __RAW__ 行恒为 __TOTAL__，是平台全局分母而非该阵容样本。</div>
</body></html>""".replace('__BODY__', body).replace('__ROWS__', str(len(rows))).replace(
        '__RAW__', str(gate['rows'])).replace('__OOR__', str(gate['avg_out_of_range'])).replace(
        '__MINAVG__', str(gate['min_avg'])).replace('__MAXAVG__', str(gate['max_avg'])).replace(
        '__TOTAL__', '{:,}'.format(int(gate['total'] or 0))).replace('__BADCNT__', str(gate['count_inconsistent']))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, 'w', encoding='utf-8').write(doc)
    print('lineups %d -> reports/lineups.html (raw %d, avg_out_of_range %d)' % (len(rows), gate['rows'], gate['avg_out_of_range']))


if __name__ == '__main__':
    main()
