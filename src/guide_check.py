"""白话攻略验收：对渲染后的 guide.html 逐条检查，而不是只查内存里的块。

规则（写给不懂统计的读者）：
1. 每个阵容段 3 个阶段、每阶段 3 问 3 答；
2. 句子按句号/逗号/分号切，切完每段不超过 20 字（标签前缀先去掉）；
3. 正文数字只允许出现在 等级/金币/人口/星级 四类里；
4. 正文不出现 T0–T3 字母档位（那是数据页用语）；
5. 附录必须写明名次是羁绊口径。
"""
import html, re, sys, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
p = os.path.join(ROOT, 'reports', 'guide.html')
doc = open(p, encoding='utf-8').read()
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

# 附录口径
app = doc.split('数据附录', 1)[-1]
if '羁绊名次' not in app or '不是阵容胜率' not in app:
    bad.append(('appendix_scope', 'missing'))
bound = doc.split('数据与边界', 1)[-1]
if 'exploratory' not in bound or '不承诺胜率' not in bound:
    bad.append(('boundary', 'missing'))

print('GUIDE_CHECK %s sections=%d issues=%d' % ('FAIL' if bad else 'PASS', len(sections), len(bad)))
for b in bad[:10]:
    print('  ', b)
sys.exit(1 if bad else 0)
