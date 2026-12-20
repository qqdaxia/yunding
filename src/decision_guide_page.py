# -*- coding: utf-8 -*-
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import md_page
SRC = os.path.join(ROOT, 'docs', 'decision_guide.md')
OUT = os.path.join(ROOT, 'reports', 'decision_guide.html')

def main():
    if not os.path.exists(SRC):
        print('decision_guide skipped: no docs/decision_guide.md'); return 0
    md = open(SRC, encoding='utf-8').read()
    banner = '<div class="note"><b>证据口径</b>：19.2 决策层攻略；机制句均附客户端技能文本或官方补丁原句；正文数字只保留等级、金币、人口、星级、装备件数五类；不承诺胜率。</div>'
    open(OUT, 'w', encoding='utf-8').write(md_page.page('云顶 19.2 决策层攻略', md, banner))
    print('decision_guide', os.path.getsize(OUT), 'bytes'); return 0

if __name__ == '__main__':
    sys.exit(main())
