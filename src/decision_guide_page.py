# -*- coding: utf-8 -*-
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import md_page
import patch_util
SRC = os.path.join(ROOT, 'docs', 'decision_guide.md')
OUT = os.path.join(ROOT, 'reports', 'decision_guide.html')

def main():
    if not os.path.exists(SRC):
        print('decision_guide skipped: no docs/decision_guide.md'); return 0
    md = open(SRC, encoding='utf-8').read()
    ver = patch_util.current_patch() or '?'
    banner = '<div class="note"><b>证据口径</b>：%s 决策层攻略；机制句均附客户端技能文本或官方补丁原句；正文数字只保留等级、金币、人口、星级四类；并按【机制】【机制·多源】【机制·待核】【机制推演】【经验】【待核】六类分级标注（其中【机制·待核】＝机制方向来自转述、本轮未取得补丁原句，正文使用处见 0.1）；不承诺胜率。证据等级上限 exploratory_only，与阵容强度 T0–T3 是两套符号。</div>' % ver
    open(OUT, 'w', encoding='utf-8').write(md_page.page('云顶 %s 决策层攻略' % ver, md, banner))
    print('decision_guide', os.path.getsize(OUT), 'bytes'); return 0

if __name__ == '__main__':
    sys.exit(main())
