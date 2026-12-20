"""解析 Wiki Module:TFTItemData/data 的 Current 数值，输出原始字段表。"""
import csv, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'raw', 'wiki', 'TFTItemData.lua')
OUT = os.path.join(ROOT, 'store', 'wiki', 'item_stats_module.csv')


def block(s, start):
    """从 start 处的 '{' 起做括号配对，返回块内文本。"""
    depth = 0
    for i in range(start, len(s)):
        if s[i] == '{':
            depth += 1
        elif s[i] == '}':
            depth -= 1
            if depth == 0:
                return s[start + 1:i]
    return ''


def main():
    s = open(SRC, encoding='utf-8').read()
    rows = []
    for m in re.finditer(r'^\t\["([^"]+)"\] = \{', s, re.M):
        name = m.group(1)
        body = block(s, s.index('{', m.start()))
        mcur = re.search(r'\["Current"\]', body, re.I)
        ci = mcur.start() if mcur else -1
        if ci < 0:
            continue
        cb = block(body, body.index('{', ci))
        si = cb.find('["stats"]')
        stats = {}
        if si >= 0:
            sb = block(cb, cb.index('{', si))
            for k, v in re.findall(r'\["([\w]+)"\]\s*=\s*(-?[0-9.]+)', sb):
                try:
                    stats[k] = float(v)
                except ValueError:
                    pass
        ri = cb.find('["recipe"]')
        recipe = ''
        if ri >= 0:
            rb = block(cb, cb.index('{', ri))
            recipe = '|'.join(re.findall(r'"([^"]+)"', rb))
        rows.append({'module_name': name, 'recipe': recipe, **stats})
    keys = sorted({k for r in rows for k in r})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader(); w.writerows(rows)
    withstat = sum(1 for r in rows if any(k not in ('module_name', 'recipe') for k in r))
    print('module items', len(rows), 'with_stats', withstat, 'fields', len(keys))


if __name__ == '__main__':
    main()
