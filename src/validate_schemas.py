"""用 pandera 对关键表做 schema 校验，替代散落的手写断言。"""
import os, sys
import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
W = os.path.join(ROOT, 'store', 'wiki')

stats_schema = DataFrameSchema(
    {
        'name': Column(str, Check.str_length(min_value=1)),
        'cost': Column(int, Check.in_range(1, 7)),
        'set': Column(int, Check.equal_to(19)),
        'star': Column(int, Check.in_range(1, 4)),
        'hp': Column(float, Check.greater_than(0)),
        'dps': Column(float, Check.greater_than_or_equal_to(0)),
        'ad': Column(float, Check.greater_than_or_equal_to(0)),
        'attack_speed': Column(float, Check.in_range(0.01, 100.0)),
        'armor': Column(float, Check.greater_than_or_equal_to(0)),
        'mr': Column(float, Check.greater_than_or_equal_to(0)),
        'start_mana': Column(float, Check.greater_than_or_equal_to(0)),
        'mana': Column(float, Check.greater_than_or_equal_to(0)),
        'attack_range': Column(float, Check.in_range(1, 10)),
    },
    checks=[Check(lambda df: ~df.duplicated(['name', 'star']).any(), error='name+star 重复')],
    coerce=True,
)

abil_schema = DataFrameSchema(
    {
        'name': Column(str, Check.str_length(min_value=1)),
        'tier': Column(float, Check.in_range(1, 7)),
        'ability': Column(str, Check.str_length(min_value=1)),
        'ap_ratios': Column(str, Check.str_length(min_value=1)),
        'hp': Column(float, Check.greater_than(0)),
        'ad': Column(float, Check.greater_than_or_equal_to(0)),
    },
    checks=[Check(lambda df: df['name'].is_unique, error='name 重复')],
    coerce=True,
)


def main():
    ok = True
    # 源数据异常隔离：攻速 >5 或 DPS >1000，页面与 Lua 模块同值，属源异常而非解析错误
    sp = os.path.join(W, 'tft_unit_stats_set19.csv')
    if os.path.exists(sp):
        import json
        df0 = pd.read_csv(sp)
        bad = df0[(df0['attack_speed'] > 5) | (df0['dps'] > 1000)]
        q = bad[['name', 'star', 'attack_speed', 'dps']].to_dict('records')
        json.dump({'reason': 'source_anomaly: attack_speed>5 or dps>1000, page and lua agree',
                   'rows': q}, open(os.path.join(W, 'quarantine.json'), 'w'), ensure_ascii=False, indent=1)
        print('quarantine %d rows: %s' % (len(q), sorted({r['name'] for r in q})))
    for path, schema, need in [
        (os.path.join(W, 'tft_unit_stats_set19.csv'), stats_schema, 94),
        (os.path.join(W, 'tft_abilities_set19.csv'), abil_schema, 94),
    ]:
        if not os.path.exists(path):
            print('MISSING', path); ok = False; continue
        df = pd.read_csv(path)
        try:
            schema.validate(df, lazy=True)
        except pa.errors.SchemaErrors as e:
            print('FAIL', os.path.basename(path)); print(e.failure_cases.head(10)); ok = False; continue
        n = len(df.drop_duplicates('name'))
        flag = 'OK' if n >= need else 'SHORT'
        print('%s %s rows=%d units=%d' % (flag, os.path.basename(path), len(df), n))
        ok = ok and n >= need
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
