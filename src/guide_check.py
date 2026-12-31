"""白话攻略 / 决策稿 / meta 稿的数字口径验收：对渲染后的 HTML 逐条检查。

规则（写给不懂统计的读者）：
1. guide.html：每个阵容段 3 个阶段、每阶段 3 问 3 答；
2. guide.html：句子按句号/逗号/分号切，切完每段不超过 20 字（标签前缀先去掉）；
3. 三页正文的数量数字只允许四类：等级 / 金币 / 人口 / 星级；
4. guide.html 阵内容段不出现 T0–T3 字母档位（那是数据页用语）；
5. guide.html 附录必须写明名次是羁绊口径。

数字扫描口径（三页同一套）：
- 白名单 = 四类数量（等级/金币/人口/星级）+ 各页已声明的非数量例外
  （阶段/回合编号、卡牌费用标签、补丁数值、羁绊档位名、专名、来源编号、
   章节号、版本号、日期、样本门常量、来源清单行数）；
- 其余一律记为「越界」，逐条打印，不截断、不静默放行；
- 百分比永远算越界（0.2 与 meta 稿口径都禁止百分比）。
"""
import html
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
GUIDE = os.path.join(ROOT, 'reports', 'guide.html')
PAGES = [
    ('decision_guide.html', os.path.join(ROOT, 'reports', 'decision_guide.html')),
    ('19.2_meta_article.html', os.path.join(ROOT, 'reports', '19.2_meta_article.html')),
]

TRAITS = ('护卫|国风|心之钢|爵士乐|古典乐|电子舞曲|K/DA|天才|经纪人|音乐制作人|主唱|安可|'
          '编舞师|大触打击乐|主宰|合成器浪潮|独立音乐人|唱片大亨|乐风仙子|8比特音乐|节奏大师')
TOKEN = re.compile(r'[A-Za-z]*[0-9][0-9A-Za-z.,:/–%-]*')


def body_text(doc):
    doc = re.sub(r'<style.*?</style>', '', doc, flags=re.S)
    doc = re.sub(r'<script.*?</script>', '', doc, flags=re.S)
    return html.unescape(re.sub(r'<[^>]+>', '\n', doc))


def section_numbers(doc):
    """本页大纲里的章节号，只用于识别“第 2.4 节”这类导航引用。"""
    out = set()
    for h in re.findall(r'<h[2-4][^>]*>(.*?)</h[2-4]>', doc, re.S):
        m = re.match(r'\s*(\d+(?:\.\d+)*)', re.sub(r'<[^>]+>', '', h))
        if m:
            out.add(m.group(1))
    return out


def classify(tok, line, start, secs):
    """返回放行类别；越界返回 'violation' / 'violation_percent'。"""
    end = start + len(tok)
    left = line[max(0, start - 10):start]
    right = line[end:end + 12]
    if tok.endswith('%'):
        return 'violation_percent'            # 百分比：任何页面都算越界
    if re.search(r'https?://|store/|\.csv|\.html|docid|src_version=', line):
        return 'path'                         # URL / 数据文件路径
    if 'D33' in line and '原始响应核验' in line:
        return 'provenance'                   # 来源核验行：抽样数/raw 文件数/命中数/访问状态
    if re.search(r'^命中 \d+）|访问受限|^TFTSet\d+$', line):
        return 'provenance'                   # 同上（来源核验行被 <code> 标签切行）
    if re.fullmatch(r'[SUDGH]-?\d+', tok) or re.fullmatch(r'[A-Z]\d–[A-Z]\d', tok) \
            or re.search(r'[A-Z]-$', left):
        return 'id'                           # S6 / U15 / D33 / G5 / H1–H3 / U-03
    if re.fullmatch(r'T\d(?:\.\d)?', tok) or re.fullmatch(r'T\d[–-]T\d', tok):
        return 'tier'                         # 阵容强度档位符号
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', tok) or re.fullmatch(r'\d{1,2}:\d{2}Z?', tok):
        return 'date'
    if (re.fullmatch(r'19(?:\.\d{1,2})[a-z]?', tok) or re.fullmatch(r'\d+\.\d+\.\d{4,}', tok)
            or re.fullmatch(r'v\d+', tok) or re.fullmatch(r'Set\d+', tok)
            or left.rstrip().endswith(('Set', '客户端'))):
        return 'version'
    if re.fullmatch(r'\d-\d(?:/\d-\d)+', tok) or re.fullmatch(r'\d{1,2}-\d{1,2}', tok):
        return 'stage'                        # 阶段/回合编号（0.2 例外 1）
    if re.fullmatch(r'\d{1,2}–\d{1,2}', tok):
        return 'population_range'             # 前排人数区间（人口类，0.4 已标【待核】）
    if re.search(r'(等级|人口|星级|金币)\s*$', left) or re.match(r'\s*(级|金币|人口|星)', right):
        return 'quantity'                     # 四类数量
    if re.search(r'(升|上|拉)\s*\d+$', line[max(0, start - 3):end]):
        return 'quantity'                     # 四类数量
    if re.match(r'\s*金(?!币)', right):
        return 'quantity'
    if re.fullmatch(r'3/4/6', tok) and re.match(r'\s*金', right):
        return 'quantity'
    if re.match(r'\s*费', right):
        return 'cost'                         # 卡牌费用标签（0.2 例外 2）
    if (left.endswith('国风') or right.lstrip().startswith(('Cuts', '比特音乐', '个霸符'))):
        return 'name'                         # 专名：国风95 / 1000 Cuts / 1个霸符 / 8比特音乐
    if re.search(r'(?:%s)\s*（?$' % TRAITS, left) and re.fullmatch(r'\d{1,2}', tok):
        return 'trait'                        # 羁绊档位名（6 护卫 / 心之钢（7））
    if re.match(r'\s*(?:%s)' % TRAITS, right):
        return 'trait'
    if tok in secs:
        return 'section'                      # 本页章节号引用
    if re.search(r'n\s*[≥<]\s*$', left):
        return 'sample_gate'                  # 0.3 声明的样本门常量
    if re.match(r'\s*(条|行|套|件|个条目)', right) or right.lstrip().startswith('confirmed'):
        return 'provenance'                   # 来源清单里的维表/公告行数
    if re.search(r'金币|人口|等级|星级', line) and re.fullmatch(r'\d{1,2}', tok) and int(tok) <= 12:
        return 'quantity'
    if re.search(r'金币', line) and re.search(r'(\d+\s*/\s*){2,}', line) and re.fullmatch(r'\d{1,3}', tok):
        return 'quantity'                     # 金币枚举链（9 / 19 / 29 …）
    if re.fullmatch(r'\d{1,3}', tok) and re.search(r'(\d+\s*/\s*){2,}', line) and '补到' in line:
        return 'quantity'
    if re.fullmatch(r'\d{1,3}', tok) and '次' in right and '金' in line:
        return 'derived'                      # 金币换算出的次数（0.2 卖价算术）
    if (re.search(r'（\d{1,2}）', line) and ('补' in line or line.count('、') >= 3)
            and re.fullmatch(r'\d{1,2}', tok) and int(tok) <= 12) or re.match(r'\s*补', right):
        return 'population'                   # 阵容构成里的“（8）”“9 补史密奇”
    if '→' in line:
        return 'patch'                        # 官方公告补丁数值（meta 稿声明为单独一类）
    return 'violation'


def scan_digits(doc):
    secs = section_numbers(doc)
    counts, bad = {}, []
    for raw in body_text(doc).split('\n'):
        line = raw.strip()
        if not line:
            continue
        for m in TOKEN.finditer(line):
            tok = m.group(0).rstrip('.,:/–-')
            if not tok:
                continue
            kind = classify(tok, line, m.start(), secs)
            counts[kind] = counts.get(kind, 0) + 1
            if kind.startswith('violation'):
                bad.append((tok, line[:110]))
    return counts, bad


def guide_sections_check(doc):
    """guide.html 专属结构检查（沿用原有规则）。"""
    bad = []
    sections = re.findall(r'<section>.*?</section>', doc, re.S)
    if len(sections) < 3:
        bad.append(('sections', len(sections)))
    for i, sec in enumerate(sections, 1):
        if sec.count('<h3>') != 3:
            bad.append(('steps_%d' % i, sec.count('<h3>')))
        if sec.count('<li>') != 9:
            bad.append(('qas_%d' % i, sec.count('<li>')))
        txt = html.unescape(re.sub(r'<[^>]+>', '\n', sec))
        if re.search(r'\bT[0-4]\b', txt):
            bad.append(('tier_letter_%d' % i, re.search(r'\bT[0-4]\b', txt).group(0)))
        for line in txt.split('\n'):
            line = line.strip()
            if not line:
                continue
            if '：' in line:
                line = line.split('：', 1)[1]
            for sent in re.split(r'[。，；]', line):
                sent = sent.strip()
                if not sent:
                    continue
                if len(sent) > 20:
                    bad.append(('too_long_%d' % i, len(sent), sent[:24]))
                rest = re.sub(r'(等级|人口|星级|金币)\s*\d+|\d+\s*(级|金币|人口|星)', '', sent)
                if re.search(r'\d', rest):
                    bad.append(('digit_%d' % i, sent[:24]))
    app = doc.split('数据附录', 1)[-1]
    if '羁绊名次' not in app or '不是阵容胜率' not in app:
        bad.append(('appendix_scope', 'missing'))
    bound = doc.split('数据与边界', 1)[-1]
    if 'exploratory' not in bound or '不承诺胜率' not in bound:
        bad.append(('boundary', 'missing'))
    return sections, bad


def main():
    doc = open(GUIDE, encoding='utf-8').read()
    sections, bad = guide_sections_check(doc)
    g_counts, g_bad = scan_digits('\n'.join(sections))
    bad += [('digit_%s' % tok, ctx) for tok, ctx in g_bad]

    report = [('guide.html', g_counts, g_bad)]
    total_bad = len(g_bad)
    for name, path in PAGES:
        if not os.path.exists(path):
            report.append((name, {}, [(name, 'missing')]))
            total_bad += 1
            continue
        counts, viol = scan_digits(open(path, encoding='utf-8').read())
        report.append((name, counts, viol))
        total_bad += len(viol)

    print('GUIDE_CHECK %s sections=%d issues=%d' % ('FAIL' if bad else 'PASS', len(sections), len(bad)))
    for b in bad:
        print('  ', b)
    print('-- 数字口径扫描（四类白名单 + 越界）--')
    for name, counts, viol in report:
        n_q = counts.get('quantity', 0)
        print('%-24s 四类=%d 越界=%d 放行类别=%s' % (
            name, n_q, len(viol),
            ', '.join('%s:%d' % (k, v) for k, v in sorted(counts.items()) if k != 'quantity') or '-'))
        for tok, ctx in viol:
            print('    越界 %-12s | %s' % (tok, ctx))
    print('GUIDE_CHECK_NUM %s 越界合计=%d' % ('FAIL' if total_bad else 'PASS', total_bad))
    return 1 if (bad or total_bad) else 0


if __name__ == '__main__':
    sys.exit(main())
