"""抓 DDragon 16.24.1 中文名与棋子-羁绊关系，落 store/wiki/ddragon_tft.json。"""
import json, os, re, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'store', 'wiki', 'ddragon_tft.json')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'}
BASE = 'https://ddragon.leagueoflegends.com/cdn/16.24.1/data/zh_CN/'


def norm(k):
    k = re.sub(r',\d+$', '', k)
    return re.sub(r'[^a-z]', '', k.lower().replace('da_', ''))


def get(name):
    req = urllib.request.Request(BASE + name, headers=UA)
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode())['data']


def main():
    ch = get('tft-champion.json'); tr = get('tft-trait.json')
    units = {}
    for k, v in ch.items():
        units[norm(k)] = {'name': v.get('name', k), 'cost': v.get('cost'), 'traits': [norm(t) for t in v.get('traits', [])]}
    traits = {norm(k): v.get('name', k) for k, v in tr.items()}
    json.dump({'units': units, 'traits': traits, 'version': '16.24.1'}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('ddragon units', len(units), 'traits', len(traits), '->', os.path.relpath(OUT, ROOT))


if __name__ == '__main__':
    main()
