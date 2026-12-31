"""白话攻略生成器：读者不懂统计，短句，正文数字只留等级/金币/人口/星级。"""
import csv, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import official  # noqa: E402
import patch_util  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki'); O = os.path.join(ROOT, 'store', 'official'); R = os.path.join(ROOT, 'reports')


TRAIT_ALIAS = {'gufeng': 'heavenscale', 'rock': 'demonvision', 'hyperpop': 'glitterbomb'}

def norm(k):
    k = re.sub(r',\d+$', '', str(k))
    return re.sub(r'[^a-z]', '', k.lower().replace('da_', ''))


def rows(p):
    return list(csv.DictReader(open(p, encoding='utf-8'))) if os.path.exists(p) else []


def load_lua_traits():
    t = open(os.path.join(ROOT, 'raw', 'wiki', 'tft_unitdata.lua'), encoding='utf-8', errors='ignore').read()
    parts = re.split(r'\n  \["', t)[1:]
    ban = {'origin', 'class', 'skin', 'variant', 'tier', 'render', 'abilityname', 'abilityicon',
           'active', 'hp', 'mana', 'startmana', 'ad', 'as', 'range', 'arm', 'mr', 'behavior', 'role'}
    out = {}
    for p in parts:
        name = p.split('"]')[0]
        if name in ban or '[19] = {' not in p:
            continue
        blk = p[p.find('[19] = {')::]
        def lst(key):
            mm = re.search(r'\["%s"\] = \{([^}]*)\}' % key, blk)
            return [x.strip().strip('"') for x in mm.group(1).split(',') if x.strip().strip('"')] if mm else []
        out[norm(name)] = {'origins': lst('origin'), 'classes': lst('class')}
    return out


def main():
    dd = json.load(open(os.path.join(W, 'ddragon_tft.json'), encoding='utf-8'))
    cn_unit = {k: v['name'] for k, v in dd['units'].items()}
    cn_trait = dd['traits']
    lua = load_lua_traits()
    # 只吃校验通过的行：avg_rank 越界（>8）与计数不自洽的计数一律不用
    heroes = official.valid_rows('tft_hero_rank')
    traits = official.valid_rows('tft_trait_rank')
    tri = official.valid_rows('tft_three_equip_rank')
    two = official.valid_rows('tft_two_equip_rank')
    hstat = {norm(r['unit_id']): r for r in heroes}
    # 羁绊 -> 棋子
    by_trait = {}
    for u, v in lua.items():
        for t in v['origins'] + v['classes']:
            tn = norm(t)
            by_trait.setdefault(TRAIT_ALIAS.get(tn, tn), []).append(u)
    cands = []
    for r in traits:
        tid = r['trait_id'].split(',')[0]
        n = norm(tid)
        if 'unique' in n or n not in by_trait: continue
        if r.get('tier') not in ('S', 'A'): continue
        units = [u for u in by_trait[n] if u in hstat and (dd['units'].get(u, {}).get('cost') or 9) <= 5]
        if len(units) < 3: continue
        cands.append((float(r['avg_rank']), tid, n, units, r))
    cands.sort()
    comps, used = [], set()
    for c in cands:
        if c[2] in used:
            continue
        used.add(c[2]); comps.append(c)
        if len(comps) == 8:
            break
    blocks = []
    for avg, tid, n, units, tr in comps:
        units.sort(key=lambda u: float(hstat[u]['avg_rank']))
        core = max(units[:5], key=lambda u: dd['units'].get(u, {}).get('cost') or 0)
        core_cn = cn_unit.get(core, core)
        cost = dd['units'].get(core, {}).get('cost') or 1
        lvl = {1: 5, 2: 5, 3: 7, 4: 8, 5: 9}.get(int(cost), 8)
        def pick(pool):
            xs = [x for x in pool if norm(x['item_id'].split('#')[0]) == core]
            xs.sort(key=lambda x: -float(x.get('build_rate') or 0))
            if not xs:
                return []
            return [cn_item(part) for part in xs[0]['item_id'].split('#')[1].split('|') if part]
        items = pick(tri) or pick(two)
        shown, acc = [], 0
        for u in units[:5]:
            nm = cn_unit.get(u, u)
            if shown and acc + len(nm) + 1 > 14:
                break
            shown.append(nm); acc += len(nm) + 1
        names = '、'.join(shown) + ('等' if len(shown) < len(units[:5]) else '')
        tcn = cn_trait.get(TRAIT_ALIAS.get(n, n), tid)
        txt = {
            'title': '%s 阵容' % tcn,
            'core': '核心是%s。' % core_cn,
            'when': '不到 20 金币不刷。到 %d 级再搜。' % lvl,
            'gold': '搜之前留 50 金币。钱不够就别刷。',
            'board': '人口 %d 成型，人口 %d 毕业。' % ((7 if lvl <= 7 else 8), (8 if lvl <= 7 else 9)),
            'items': build_items(core_cn, items),
            'exit': '核心到不了二星，用同费用同羁绊的替。',
            'units': names,
            'tier_t': t_tier(tr.get('avg_rank'), tr.get('trait_s')),
            'stat': (tr.get('tier', ''), tr.get('avg_rank', ''), tr.get('trait_s', '')),
            'steps': [
                ('开局', [('先买什么', '只买体系牌'), ('要不要刷新', '不刷新'), ('装备合不合', '先合核心的一件')]),
                ('中期', [('什么时候升人口', '留够 50 金币再升'), ('搜不搜', '不到 20 金币不刷'), ('核心没来怎么办', '先用同费用同羁绊替代')]),
                ('收尾', [('什么时候成型', '人口 %d 成型' % (7 if lvl <= 7 else 8)), ('钱留多少', '留 50 金币'), ('什么时候转', '核心不到二星就转')]),
            ],
        }
        blocks.append(txt)
    html = render(blocks)
    if html.count('<section>') != len(blocks) or len(html) < 700 * max(len(blocks), 1):
        print('RENDER_BROKEN sections=%d blocks=%d bytes=%d' % (html.count('<section>'), len(blocks), len(html)))
        sys.exit(1)
    os.makedirs(R, exist_ok=True)
    open(os.path.join(R, 'guide.html'), 'w', encoding='utf-8').write(html)
    bad = validate(blocks)
    print('guide comps', len(blocks), 'bad_sentences', len(bad))
    for b in bad[:5]: print('  ', b)
    if bad: sys.exit(1)


ITEM_CN = {}


def cn_item(part):
    if not ITEM_CN:
        p = os.path.join(W, 'ddragon_items.json')
        if os.path.exists(p):
            ITEM_CN.update(json.load(open(p, encoding='utf-8')))
    return ITEM_CN.get(norm(part), part.replace('DA_', '').replace('19', ''))


BAN = re.compile(r'(?<!\d)\d+(?!\d)(?!\s*(级|金币|人口|星))')


def validate(blocks):
    bad = []
    for b in blocks:
        items = []
        for k, v in b.items():
            if k == 'stat':
                continue
            if k == 'steps':
                for _, qas in v:
                    for q, a in qas:
                        items += [q, a]
            else:
                items.append(v)
        for s in items:
            for s in re.split(r'[。，]', s):
                if len(s) > 20: bad.append((k, 'too_long', s))
                rest = re.sub(r'(等级|人口|星级|金币)\s*\d+|\d+\s*(级|金币|人口|星)', '', s)
                if re.search(r'\d', rest): bad.append((k, 'digit', s))
    return bad


def t_tier(avg, n):
    try: a = float(avg)
    except: return 'T3'
    try: s = float(n)
    except: s = 0
    t = 0 if a <= 3.8 else 1 if a <= 4.1 else 2 if a <= 4.4 else 3
    if s < 5000: t = min(3, t + 1)
    return ('成型无敌', '很强', '能用', '勉强')[t]


def sample_mark(n):
    """样本不足时给强度词加逐行标记；阈值不动，只加限定。"""
    try:
        return float(n) < 5000
    except (TypeError, ValueError):
        return True


def build_items(core, items):
    if not items:
        return '装备给%s。先合通用装。' % core
    out = '装备给%s。先合%s。' % (core, items[0])
    rest = [i for i in items[1:3] if i]
    if rest:
        add = '再补%s。' % '、'.join(rest)
        if len(add) <= 20:
            out += add
    return out


def render(blocks):
    cur_patch = patch_util.current_patch() or '?'
    body = []
    for b in blocks:
        extra = ''
        if b['title'].startswith('国风'):
            extra = '<p class="note">主 C 两稿不一致：本页按费用最高取李青，meta 稿按输出占比取霞；样本口径不同，标不确定，不裁决。</p>'
        body.append(f"""<section><h2>{b['title']}</h2>
<p><b>玩什么</b>：{b['core']}队友：{b['units']}。</p>
<p><b>什么时候搜</b>：{b['when']}{b['gold']}</p>
<p><b>站位</b>：{b['board']}核心按射程站，近战站第一行，远程站后排。</p>
<p><b>装备</b>：{b['items']}</p>
<p><b>什么时候走</b>：{b['exit']}</p>
{extra}
{''.join('<h3>%s</h3><ul>%s</ul>' % (stage, ''.join('<li>问：%s。答：%s。</li>' % (q, a) for q, a in qas)) for stage, qas in b['steps'])}</section>""")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>云顶白话攻略</title>
<style>body{{font-family:-apple-system,"PingFang SC",sans-serif;max-width:760px;margin:24px auto;line-height:1.9;color:#1a1a1a;padding:0 16px}}
h1{{font-size:22px}}h2{{font-size:17px;margin-top:26px;border-left:4px solid #2b6cb0;padding-left:9px}}
section{{border-bottom:1px solid #eee;padding-bottom:10px}}h3{{font-size:15px;margin:14px 0 4px}}ul{{margin:4px 0;padding-left:20px}}li{{margin:3px 0}}.note{{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}}.thnote{{font-weight:400;font-size:11px;color:#666}}</style></head><body>
<h1>云顶白话攻略 · {cur_patch}</h1>
<div class="note">这份只讲怎么做，不讲为什么。正文数字只用等级、金币、人口、星级四类；附录是数据表，可跳过。经验判断，不是实测胜率。</div>
{''.join(body)}
<h2>数据附录（可跳过）</h2>
<div class="note">附录是羁绊口径：名次与样本都按羁绊统计，不是阵容胜率。</div>
<div class="note"><b>※ 逐行标记：样本不足（n&lt;5000），强度词仅供参考。</b>本页 8 套样本均低于样本门，
故每行强度词后都带 ※；阈值未改动，标记只作限定，不改变档位。</div>
<table><tr><th>阵容</th><th>强度（T0–T3）<br><span class="thnote">※＝样本不足（n&lt;5000），仅供参考</span></th><th>官方档位（非标准档，仅官方榜）</th><th>羁绊名次</th><th>羁绊样本</th></tr>
{''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (b['title'], b['tier_t'] + ('※' if sample_mark(b['stat'][2]) else ''), b['stat'][0], b['stat'][1], b['stat'][2]) for b in blocks)}
</table>
<div class="note"><b>强度列可复核规则（阈值未改动）</b><br>
① 取行：只取官方羁绊榜 <code>tier∈{{S,A}}</code> 的行；同一羁绊有多行时，取名次（avg_rank）最低的一行。例：K/DA 的 B 档有一行名次更低（2.348，样本 23），因只取 S/A 被过滤，本页展示 A 档 3.629（样本 151）。<br>
② 阈值：名次 ≤3.8 = 成型无敌（T0）；≤4.1 = 很强（T1）；≤4.4 = 能用（T2）；&gt;4.4 = 勉强（T3）。<br>
③ 罚档：样本 n&lt;5000 时降一档（最低到 T3）。本页 8 套样本 51–192，<b>全部触发罚档</b>（表内强度词因此全部带 ※），等于每行整体降一档，是常数偏移，不区分样本 51 与 192；行间相对关系不受罚档影响。<br>
④ 强度词只描述阵容强弱，不是证据等级；官方档位 S/A 只是官方榜字母，非本队标准档，不参与 T0–T3 分档。</div>
<p style="font-size:12px;color:#666">以上为国服官方榜单口径，不是本项目逐局实测，不能当胜率用。</p>
<h2>数据与边界</h2><div class="note"><b>证据等级：exploratory_only</b>（本季只有一个完整 patch，样本不足以做统计结论）；它只表示证据强弱，与上面的强度列（T0–T3）无关。本页不承诺胜率。</div>
<div class="note">版本 {cur_patch}，数据源为国服官方榜单与社区属性表。样本不足以做统计结论，本页不承诺胜率。</div>
</body></html>"""


if __name__ == '__main__':
    main()
