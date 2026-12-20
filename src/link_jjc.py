"""把金铲铲快照页复制进发布目录，避免入口页链到发布包之外（断链）。

金铲铲是独立产品线：这里只做发布搬运，不改内容、不混口径。
"""
import os, shutil, datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.abspath(os.path.join(ROOT, '..', 'jjc_harness', 'reports', 'jjc.html'))
DST = os.path.join(ROOT, 'reports', 'jjc.html')

def _rows(path):
    with open(path, encoding='utf-8-sig') as f:
        return max(0, sum(1 for _ in f) - 1)

if not os.path.exists(SRC):
    dim = os.path.join(ROOT, 'store', 'dim')
    parts = [
        ('棋子（canonical）', 'dim_jjc_champion.csv'),
        ('棋子（含 cid）', 'dim_jjc_champion_cid.csv'),
        ('羁绊', 'dim_jjc_trait.csv'),
        ('装备', 'dim_jjc_item.csv'),
        ('官方阵容', 'dim_jjc_lineup.csv'),
    ]
    trs = ''.join('<tr><td>%s</td><td>%d</td></tr>' % (name, _rows(os.path.join(dim, fn)))
                  for name, fn in parts if os.path.exists(os.path.join(dim, fn)))
    note = ('<html><head><meta charset="utf-8"><title>金铲铲之战 · 19.19.3 数据快照</title></head>'
            '<body><h1>金铲铲之战 · 19.19.3 数据快照</h1>'
            '<p>金铲铲是独立产品线，版本 19.19.3（S20）。单一来源，无逐局分母，'
            '任何率值不可与云顶之弈互算。</p>'
            '<table border="1" cellspacing="0" cellpadding="6"><tr><th>表</th><th>行数</th></tr>'
            + trs + '</table>'
            '<p>推荐层见 <a href="jjc_v0.html">jjc_v0.html</a>（F0–F3 · v1.3，机制闭合，非强度榜）。</p>'
            '<p>旧 19.19.2 快照已过期，不得引用。</p></body></html>')
    open(DST, 'w', encoding='utf-8').write(note)
    print('jjc page built from dim_jjc')
    raise SystemExit(0)

s = open(SRC, encoding='utf-8').read()
stamp = ('<div style="background:#fff4e5;border-left:3px solid #e08a00;padding:10px;margin:16px 0;font-size:13px">'
         '本页由 jjc_harness 生成，复制于 %s。金铲铲是独立产品线，数据为单一来源 T4，'
         '无对局分母，任何率值不可与云顶互算。</div>') % datetime.date.today().isoformat()
s = s.replace('</body>', stamp + '</body>') if '</body>' in s else s + stamp
open(DST, 'w', encoding='utf-8').write(s)
print('jjc.html copied', len(s), 'bytes')
