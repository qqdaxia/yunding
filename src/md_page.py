# -*- coding: utf-8 -*-
"""极简 markdown -> HTML。"""
import html as _html
import re


def inline(s):
    s = _html.escape(s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    return s


def convert(md):
    out, i, n = [], 0, len(md.splitlines())
    lines = md.splitlines()
    while i < n:
        ln = lines[i]
        if not ln.strip():
            i += 1; continue
        m = re.match(r'^(#{1,4})\s+(.*)$', ln)
        if m:
            lv = len(m.group(1))
            out.append('<h%d>%s</h%d>' % (lv, inline(m.group(2)), lv)); i += 1; continue
        if ln.lstrip().startswith('|'):
            rows = []
            while i < n and lines[i].lstrip().startswith('|'):
                rows.append(lines[i].strip()); i += 1
            cells = [[c.strip() for c in r.strip('|').split('|')] for r in rows]
            body = [c for c in cells if not all(re.match(r'^:?-{2,}:?$', x or '') for x in c)]
            if body:
                out.append('<table>')
                out.append('<tr>' + ''.join('<th>%s</th>' % inline(x) for x in body[0]) + '</tr>')
                for r in body[1:]:
                    out.append('<tr>' + ''.join('<td>%s</td>' % inline(x) for x in r) + '</tr>')
                out.append('</table>')
            continue
        if re.match(r'^\s*[-*]\s+', ln):
            out.append('<ul>')
            while i < n and re.match(r'^\s*[-*]\s+', lines[i]):
                out.append('<li>%s</li>' % inline(re.sub(r'^\s*[-*]\s+', '', lines[i]))); i += 1
            out.append('</ul>'); continue
        if re.match(r'^\s*\d+\.\s+', ln):
            out.append('<ol>')
            while i < n and re.match(r'^\s*\d+\.\s+', lines[i]):
                out.append('<li>%s</li>' % inline(re.sub(r'^\s*\d+\.\s+', '', lines[i]))); i += 1
            out.append('</ol>'); continue
        para = [ln]; i += 1
        while i < n and lines[i].strip() and not re.match(r'^(#{1,4}\s|\|)', lines[i]) and not re.match(r'^\s*[-*]\s+', lines[i]):
            para.append(lines[i]); i += 1
        out.append('<p>%s</p>' % inline(' '.join(x.strip() for x in para)))
    return '\n'.join(out)


def page(title, md, banner=''):
    css = ('body{font-family:-apple-system,"PingFang SC",system-ui;max-width:980px;margin:30px auto;line-height:1.7;color:#1a1a1a;padding:0 18px}'
           'h1{font-size:24px}h2{font-size:19px;margin-top:28px}h3{font-size:16px}'
           'table{border-collapse:collapse;width:100%;margin:10px 0 22px;font-size:14px}th,td{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}'
           'th{background:#f6f6f6}code{background:#f4f4f4;padding:1px 4px;border-radius:3px}'
           '.note{background:#fff4e5;border-left:4px solid #e8912d;padding:10px 14px;font-size:13px}')
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>%s</title><style>%s</style></head><body>'
            '%s<h1>%s</h1>\n%s\n</body></html>') % (_html.escape(title), css, banner, _html.escape(title), convert(md))
