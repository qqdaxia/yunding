# -*- coding: utf-8 -*-
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import md_page
SRC = os.path.join(ROOT, 'docs', 'jjc_v0.md')
OUT = os.path.join(ROOT, 'reports', 'jjc_v0.html')

def main():
    if os.path.exists(OUT):
        print('jjc_v0 page kept as delivered'); return 0
    if not os.path.exists(SRC):
        print('jjc_v0 skipped: no docs/jjc_v0.md'); return 0
    md = open(SRC, encoding='utf-8').read()
    banner = '<div class="note"><b>标签</b>：【机制闭合·非强度榜】【无逐局验证】【19.19.3】；44 项即官方 44 套阵容的重排，只覆盖这 44 套。v1.3 只改文案与版本号，tier/delta/pop 与 44=34+10 未改。</div>'
    open(OUT, 'w', encoding='utf-8').write(md_page.page('金铲铲 19.19.3 推荐层 v1.3', md, banner))
    print('jjc_v0', os.path.getsize(OUT), 'bytes'); return 0

if __name__ == '__main__':
    sys.exit(main())
