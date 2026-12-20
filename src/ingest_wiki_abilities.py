"""解析 LoL Wiki 的 Module:TFTUnitData/data，抽 Set 19 的技能与系数。

数据页：https://wiki.leagueoflegends.com/en-us/Module:TFTUnitData/data?action=raw
许可：CC BY-SA 3.0。抓取需 curl --http2 + 浏览器 UA。
"""
import re, json, hashlib, os, csv, datetime
from wikifetch import get as wget

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'wiki'); OUT = os.path.join(ROOT, 'store', 'wiki')
os.makedirs(RAW, exist_ok=True); os.makedirs(OUT, exist_ok=True)
URL = 'https://wiki.leagueoflegends.com/en-us/Module:TFTUnitData/data?action=raw'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
RAW_PATH = os.path.join(RAW, 'tft_unitdata.lua')


def fetch():
    data, how = wget(URL, RAW_PATH)
    print('fetch', how, len(data))
    return data


def block_end(s, start):
    """start 指向 '{'，返回匹配的 '}' 之后的位置，跳过 Lua 字符串。"""
    depth = 0; i = start; in_str = False
    while i < len(s):
        c = s[i]
        if in_str:
            if c == '\\':
                i += 2; continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    return i + 1
        i += 1
    return -1


def field_str(blk, key):
    m = re.search(r'\["%s"\]\s*=\s*"((?:[^"\\]|\\.)*)"' % key, blk)
    return m.group(1).replace('\\"', '"').replace('\\\\', '\\') if m else ''


def field_num(blk, key):
    m = re.search(r'\["%s"\]\s*=\s*([\d.]+)' % key, blk)
    return float(m.group(1)) if m else None


def main():
    data = fetch(); t = data.decode('utf-8', 'ignore')
    champs = list(re.finditer(r'\n  \["([^"]+)"\] = \{', t))
    rows = []
    for m in champs:
        name = m.group(1)
        cstart = m.end() - 1
        cend = block_end(t, cstart)
        if cend < 0:
            continue
        cblk = t[cstart:cend]
        sm = re.search(r'\n      \[19\] = \{', cblk)
        if not sm:
            continue
        sblk = cblk[sm.end() - 1:block_end(cblk, sm.end() - 1)]
        ap = ['/'.join(x.strip() for x in g.split('|')) for g in re.findall(r'\{\{ap\|([^}]*)\}\}', sblk)]
        rows.append(dict(
            name=name,
            tier=field_num(sblk, 'tier'),
            ability=field_str(sblk, 'abilityname'),
            passive=field_str(sblk, 'passive'),
            active=field_str(sblk, 'active'),
            hp=field_num(sblk, 'hp'), mana=field_num(sblk, 'mana'),
            start_mana=field_num(sblk, 'startmana'),
            ad=field_num(sblk, 'ad'), attack_speed=field_num(sblk, 'as'),
            attack_range=field_num(sblk, 'range'),
            armor=field_num(sblk, 'arm'), mr=field_num(sblk, 'mr'),
            behavior=field_str(sblk, 'behavior'),
            ap_ratios=';'.join(ap),
        ))
    rows.sort(key=lambda r: (r['tier'] or 0, r['name']))
    p = os.path.join(OUT, 'tft_abilities_set19.csv')
    with open(p, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    meta = dict(source='community_wiki', url=URL, license='CC BY-SA 3.0',
                fetched_at=datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec='seconds'),
                raw_sha256=hashlib.sha256(data).hexdigest(), raw_bytes=len(data),
                units=len(rows), with_ability=sum(1 for r in rows if r['ability']),
                with_ap_ratio=sum(1 for r in rows if r['ap_ratios']),
                sample=[(r['name'], r['tier'], r['hp'], r['ad'], r['ap_ratios'][:40]) for r in rows[:5]])
    json.dump(meta, open(os.path.join(OUT, 'tft_abilities_set19.meta.json'), 'w'), ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
