"""用 luaparser 独立复核 CSV：Lua AST -> Set 19 字段，与解析结果逐项比对。"""
import io, contextlib, csv, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'raw', 'wiki', 'tft_unitdata.lua')
CSV = os.path.join(ROOT, 'store', 'wiki', 'tft_abilities_set19.csv')


def main():
    from luaparser import ast
    from luaparser.astnodes import Table, Number, String
    src = open(SRC, encoding='utf-8', errors='ignore').read().replace('-- <pre>\n', '', 1)
    with contextlib.redirect_stdout(io.StringIO()):
        tree = ast.parse(src)

    def kv(tb):
        d = {}
        for f in tb.fields:
            k = f.key
            key = k.s if isinstance(k, String) else (k.n if isinstance(k, Number) else None)
            if key is not None:
                d[key] = f.value
        return d

    champs = kv(tree.body.body[0].values[0])
    lua = {}
    for name, tb in champs.items():
        s19 = kv(tb).get(19)
        if not isinstance(s19, Table):
            continue
        f = kv(s19)
        num = lambda x: float(f[x].n) if isinstance(f.get(x), Number) else None
        lua[name] = dict(hp=num('hp'), ad=num('ad'), mana=num('mana'), armor=num('arm'), mr=num('mr'),
                         attack_speed=num('as'), attack_range=num('range'),
                         ability=f['abilityname'].s if isinstance(f.get('abilityname'), String) else '')
    rows = list(csv.DictReader(open(CSV, encoding='utf-8')))
    bad = []
    for r in rows:
        L = lua.get(r['name'])
        if not L:
            bad.append((r['name'], 'missing')); continue
        for k in ['hp', 'ad', 'mana', 'armor', 'mr', 'attack_speed', 'attack_range']:
            cv = float(r[k]) if r[k] else None
            if L[k] is None or cv is None or abs(L[k] - cv) > 1e-6:
                bad.append((r['name'], k, L[k], cv))
        if L['ability'] != r['ability']:
            bad.append((r['name'], 'ability', L['ability'], r['ability']))
    print('lua set19 %d, csv %d, mismatches %d' % (len(lua), len(rows), len(bad)))
    if bad:
        print('first:', bad[:5]); raise SystemExit(1)


if __name__ == '__main__':
    main()
