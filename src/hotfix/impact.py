#!/usr/bin/env python3
"""第 3 层：影响映射。

映射路径（全部只读现有维表，不改 dim）：
- TFT：dim_v2 实体表 + dim_v2/dim_alias.csv（仅 active）+ dim_tft_unit_xwalk.csv
       + store/dim/dim_tft_champion.csv 旧 key 经 xwalk 桥接。
- JJC：store/dim/dim_jjc_{champion,trait,item}.csv（当前 19.19.3 层）。
- 输出主键统一 game:etype:sid；映射不到进 unmapped，多命中判 ambiguous，禁止强行合并。
"""
import csv
import os
import re
import unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
ETYPE_LETTER = {'unit': 'u', 'trait': 't', 'item': 'i', 'augment': 'a', 'lineup': 'l'}
KEY_RE = re.compile(r'^(tft|jjc):([utial]):([0-9]+)(#[A-Za-z0-9_.-]+)?$')

_RESOLVER_CACHE = {}


def norm(text):
    return ''.join(unicodedata.normalize('NFKC', text or '').split()).casefold()


def _read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


class EntityResolver:
    def __init__(self, root=ROOT):
        self.root = root
        dim2 = os.path.join(root, 'store', 'dim_v2')
        dim1 = os.path.join(root, 'store', 'dim')
        self.alias_rows = _read_csv(os.path.join(dim2, 'dim_alias.csv'))
        self.xwalk_rows = _read_csv(os.path.join(dim2, 'dim_tft_unit_xwalk.csv'))
        self.tft_tables = {
            'unit': ('unit_key', _read_csv(os.path.join(dim2, 'dim_tft_unit.csv'))),
            'trait': ('trait_key', _read_csv(os.path.join(dim2, 'dim_tft_trait.csv'))),
            'item': ('item_key', _read_csv(os.path.join(dim2, 'dim_tft_item.csv'))),
            'augment': ('augment_key', _read_csv(os.path.join(dim2, 'dim_tft_augment.csv'))),
        }
        self.jjc_tables = {
            'unit': ('chess_id', _read_csv(os.path.join(dim1, 'dim_jjc_champion.csv'))),
            'trait': ('trait_id', _read_csv(os.path.join(dim1, 'dim_jjc_trait.csv'))),
            'item': ('equip_id', _read_csv(os.path.join(dim1, 'dim_jjc_item.csv'))),
        }
        self.jjc_augments = _read_csv(os.path.join(dim2, 'dim_jjc_augment.csv'))
        self.legacy_tft_champion = _read_csv(os.path.join(dim1, 'dim_tft_champion.csv'))
        self.legacy_tft_trait = _read_csv(os.path.join(dim1, 'dim_tft_trait.csv'))
        self.legacy_tft_item = _read_csv(os.path.join(dim1, 'dim_tft_item.csv'))
        self.legacy_unit_to_entity = {}
        for r in self.xwalk_rows:
            lk = r.get('legacy_key')
            if lk:
                self.legacy_unit_to_entity[lk] = r.get('entity_key')
        self.dim_keys = set()
        self._name_by_key = {}
        for etype, (keycol, rows) in self.tft_tables.items():
            for r in rows:
                key = r.get(keycol)
                if key:
                    self.dim_keys.add(key)
                    self._name_by_key[key] = r.get('name') or r.get('name_en') or ''
        for etype, (keycol, rows) in self.jjc_tables.items():
            for r in rows:
                sid = r.get(keycol)
                if sid:
                    key = 'jjc:%s:%s' % (ETYPE_LETTER[etype], sid)
                    self.dim_keys.add(key)
                    self._name_by_key[key] = r.get('name') or ''
        for r in self.jjc_augments:
            key = r.get('augment_key')
            if key:
                self.dim_keys.add(key)
                self._name_by_key[key] = r.get('name') or ''

    def _candidate(self, entity_key, etype, name, rule):
        return {'entity_key': entity_key, 'etype': etype, 'name': name, 'rule': rule}

    def _add(self, out, entity_key, etype, name, rule):
        if entity_key and entity_key in self.dim_keys:
            out.append(self._candidate(entity_key, etype, name or self._name_by_key.get(entity_key, ''), rule))

    def resolve(self, mention, etype=None, game='tft'):
        """返回 mapped / unmapped；永不猜测、不跨游戏合并。"""
        if mention is None or not str(mention).strip():
            return {'status': 'unmapped', 'reason': 'no_mention'}
        n = norm(mention)
        cands = []

        # 1) dim_alias：只认 active，candidate 永不参与解析
        for a in self.alias_rows:
            if a.get('game') != game or a.get('status') != 'active':
                continue
            if etype and a.get('etype') != etype:
                continue
            if a.get('alias_norm') == n or norm(a.get('alias')) == n:
                self._add(cands, a.get('entity_key'), a.get('etype'), None, 'dim_alias')

        if game == 'tft':
            # 2) dim_tft_unit_xwalk：中英文名 / ddragon / 旧 key
            if etype in (None, 'unit'):
                for r in self.xwalk_rows:
                    names = [r.get('name_cn'), r.get('name_en'), r.get('ddragon_key'), r.get('legacy_key')]
                    if any(norm(x) == n for x in names if x):
                        self._add(cands, r.get('entity_key'), 'unit', r.get('name_cn') or r.get('name_en'), 'dim_tft_unit_xwalk')
            # 3) dim_v2 canonical name
            for et in (['unit', 'trait', 'item', 'augment'] if etype is None else [etype]):
                keycol, rows = self.tft_tables.get(et, (None, []))
                for r in rows:
                    names = [r.get('name'), r.get('name_en'), r.get('api_name')]
                    if any(norm(x) == n for x in names if x):
                        self._add(cands, r.get(keycol), et, r.get('name'), 'dim_v2.%s.name' % et)
            # 4) store/dim 旧表：棋子旧 key 经 xwalk 桥接
            if etype in (None, 'unit'):
                for r in self.legacy_tft_champion:
                    names = [r.get('name_cn'), r.get('name_en')]
                    if any(norm(x) == n for x in names if x):
                        lk = r.get('unit_key')
                        ek = self.legacy_unit_to_entity.get(lk)
                        self._add(cands, ek, 'unit', r.get('name_cn') or r.get('name_en'),
                                  'store/dim/dim_tft_champion+xwalk')
        elif game == 'jjc':
            # 5) store/dim 当前 JJC 层（19.19.3）
            for et in (['unit', 'trait', 'item'] if etype is None else [etype]):
                if et not in self.jjc_tables:
                    continue
                keycol, rows = self.jjc_tables[et]
                for r in rows:
                    if norm(r.get('name')) == n:
                        sid = r.get(keycol)
                        ek = 'jjc:%s:%s' % (ETYPE_LETTER[et], sid)
                        fname = {'unit': 'champion', 'trait': 'trait', 'item': 'item'}[et]
                        self._add(cands, ek, et, r.get('name'), 'store/dim/dim_jjc_%s' % fname)

        unique = {}
        for c in cands:
            if c['entity_key'] not in unique:
                unique[c['entity_key']] = c
        if not unique:
            return {'status': 'unmapped', 'reason': 'not_found'}
        if len(unique) > 1:
            return {
                'status': 'unmapped',
                'reason': 'ambiguous',
                'candidates': sorted(unique.keys()),
            }
        c = next(iter(unique.values()))
        return {
            'status': 'mapped',
            'entity_key': c['entity_key'],
            'entity_type': c['etype'],
            'name': c['name'],
            'rule': c['rule'],
        }

    def entity_exists(self, entity_key):
        if not entity_key:
            return False
        if entity_key in self.dim_keys:
            return True
        m = KEY_RE.match(str(entity_key))
        if m and m.group(4):
            # 命名规范登记的复合变体键：基键必须在 dim 中
            return '%s:%s:%s' % (m.group(1), m.group(2), m.group(3)) in self.dim_keys
        return False


def get_resolver(root=ROOT):
    key = os.path.abspath(root)
    if key not in _RESOLVER_CACHE:
        _RESOLVER_CACHE[key] = EntityResolver(root)
    return _RESOLVER_CACHE[key]


def entity_exists(entity_key, root=ROOT):
    return get_resolver(root).entity_exists(entity_key)


def build_catalog(game='tft', root=ROOT):
    """为第 2 层提供实体提及词表（只用于发现 mention，权威映射仍在 resolve）。"""
    r = get_resolver(root)
    entries = []
    seen = set()

    def add(et, mention):
        if not mention or not str(mention).strip():
            return
        key = (game, et, norm(mention))
        if key in seen:
            return
        seen.add(key)
        entries.append({'game': game, 'etype': et, 'mention': str(mention).strip(), 'mention_norm': norm(mention)})

    for a in r.alias_rows:
        if a.get('game') == game and a.get('status') == 'active':
            add(a.get('etype'), a.get('alias'))

    if game == 'tft':
        for et, (_, rows) in r.tft_tables.items():
            for row in rows:
                add(et, row.get('name'))
        for row in r.xwalk_rows:
            for field in ('name_cn', 'name_en', 'ddragon_key'):
                add('unit', row.get(field))
        for row in r.legacy_tft_champion:
            add('unit', row.get('name_cn'))
            add('unit', row.get('name_en'))
        for row in r.legacy_tft_trait:
            add('trait', row.get('name_cn'))
        for row in r.legacy_tft_item:
            add('item', row.get('name_cn'))
    elif game == 'jjc':
        for et, (_, rows) in r.jjc_tables.items():
            for row in rows:
                add(et, row.get('name'))
        for row in r.jjc_augments:
            add('augment', row.get('name'))

    entries.sort(key=lambda x: len(x['mention_norm']), reverse=True)
    return entries


def map_diff(diff, resolver=None):
    resolver = resolver or get_resolver(ROOT)
    res = resolver.resolve(diff.get('entity_mention'), etype=diff.get('entity_type'),
                           game=diff.get('game', 'tft'))
    out = dict(diff)
    if res['status'] == 'mapped':
        out['entity_key'] = res['entity_key']
        out['entity_name'] = res['name']
        out['entity_type'] = res['entity_type']
        out['mapping_status'] = 'mapped'
        out['mapping_rule'] = res['rule']
        out.pop('unmapped_reason', None)
    else:
        out['entity_key'] = None
        out['entity_name'] = None
        out['mapping_status'] = 'unmapped'
        out['mapping_rule'] = None
        out['unmapped_reason'] = res.get('reason', 'not_found')
        if res.get('candidates'):
            out['unmapped_candidates'] = res['candidates']
    return out


def map_diffs(diffs, resolver=None):
    """给候选 diff 编号并映射；返回 (mapped_diffs, unmapped_list)。"""
    resolver = resolver or get_resolver(ROOT)
    mapped_diffs = []
    unmapped = []
    for i, d in enumerate(diffs, 1):
        d = dict(d)
        d['diff_id'] = 'd%03d' % i
        m = map_diff(d, resolver=resolver)
        mapped_diffs.append(m)
        if m.get('mapping_status') != 'mapped':
            item = {
                'diff_id': m['diff_id'],
                'entity_mention': m.get('entity_mention'),
                'entity_type': m.get('entity_type'),
                'reason': m.get('unmapped_reason'),
                'source_quote': m.get('source_quote'),
            }
            if m.get('unmapped_candidates'):
                item['candidates'] = m['unmapped_candidates']
            unmapped.append(item)
    return mapped_diffs, unmapped


def build_impact(mapped_diffs):
    """按实体汇总受影响清单（只收 mapped 记录）。"""
    buckets = {'unit': {}, 'trait': {}, 'item': {}}
    for d in mapped_diffs:
        if d.get('mapping_status') != 'mapped' or d.get('parse_status') != 'parsed':
            continue
        etype = d.get('entity_type')
        if etype not in buckets:
            continue
        key = d.get('entity_key')
        entry = buckets[etype].setdefault(key, {
            'entity_key': key,
            'entity_type': etype,
            'name': d.get('entity_name'),
            'fields': [],
            'diff_ids': [],
        })
        if d.get('field') not in entry['fields']:
            entry['fields'].append(d.get('field'))
        if d.get('diff_id') and d['diff_id'] not in entry['diff_ids']:
            entry['diff_ids'].append(d['diff_id'])
    return {
        'units': list(buckets['unit'].values()),
        'traits': list(buckets['trait'].values()),
        'items': list(buckets['item'].values()),
    }


if __name__ == '__main__':
    r = get_resolver()
    for case in [('Elise', 'unit', 'tft'), ('伊莉丝', None, 'tft'), ('Ionic Spark', 'item', 'tft'),
                 ('离子火花', None, 'tft'), ('离子火花', 'item', 'tft'), ('Unknown Blade', 'item', 'tft'),
                 ('Ionic Spark', 'item', 'jjc'), ('伊莉丝', 'unit', 'jjc')]:
        print(case, '->', r.resolve(*case))
