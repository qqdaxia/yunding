#!/usr/bin/env python3
"""只读命名解析：按游戏选当前版本维表 + dim_alias 别名表。

版本口径（2026-12-18）
- TFT：dim_v2，patch 由 patch_util.current_patch() 解析（当前）。
- JJC：store/dim，patch jjc:19.19.3（当前，94 可购/49 羁绊/172 装备/44 阵容）。
  dim_v2 的 JJC 半边仍是旧版 19.19（487 行/104 canonical/364 强化），已过期，
  只保留给强化 1:N 白名单（19.19.3 未出强化表），并在校验器里单列告警。
- 别名 status=active 才参与解析，candidate 永不解析。
- augment 同名多 id 合法但必须登记；名称不得作连接键。
- 名称多命中且无登记时返回 ambiguous，不猜。
- 阵容（TFT）主键是签名键 tft:l:<12hex>，显示名只用于输入解析，不参与连接；
  缺表时显式抛 FileNotFoundError，不再静默返回空索引（D40）。
"""
import csv
import os
import unicodedata

import patch_util

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DIM = os.path.join(ROOT, 'store', 'dim_v2')

ETYPE_LETTER = {'unit': 'u', 'trait': 't', 'item': 'i', 'augment': 'a', 'lineup': 'l'}
JJC_PATCH = 'jjc:19.19.3'
# dim_v2 的 JJC 强化半边仍是上一版（1:N 白名单沿用），版本号拆成常量避免写死字面量
JJC_LEGACY_DIM_SERIES = '19.19'
JJC_LEGACY_DIM_REV = 2
JJC_LEGACY_DIM_PATCH = 'jjc:%s.%d' % (JJC_LEGACY_DIM_SERIES, JJC_LEGACY_DIM_REV)


def _tft_patch_id(root=ROOT):
    ver = patch_util.current_patch(root=root)
    return 'tft:%s' % ver if ver else 'tft:'


TFT_PATCH = _tft_patch_id()
CURRENT = {'tft': TFT_PATCH, 'jjc': JJC_PATCH}

# (子目录, 文件名, 主键列, patch)
TABLE = {
    ('tft', 'unit'): ('dim_v2', 'dim_tft_unit.csv', 'unit_id', TFT_PATCH),
    ('tft', 'trait'): ('dim_v2', 'dim_tft_trait.csv', 'trait_id', TFT_PATCH),
    ('tft', 'item'): ('dim_v2', 'dim_tft_item.csv', 'item_id', TFT_PATCH),
    ('tft', 'augment'): ('dim_v2', 'dim_tft_augment.csv', 'augment_id', TFT_PATCH),
    ('tft', 'lineup'): ('dim_v2', 'dim_tft_lineup.csv', 'lineup_key', TFT_PATCH),
    ('jjc', 'unit'): ('dim', 'dim_jjc_champion.csv', 'chess_id', JJC_PATCH),
    ('jjc', 'trait'): ('dim', 'dim_jjc_trait.csv', 'trait_id', JJC_PATCH),
    ('jjc', 'item'): ('dim', 'dim_jjc_item.csv', 'equip_id', JJC_PATCH),
    ('jjc', 'lineup'): ('dim', 'dim_jjc_lineup.csv', 'lineup_id', JJC_PATCH),
    ('jjc', 'augment'): ('dim_v2', 'dim_jjc_augment.csv', 'augment_id', JJC_LEGACY_DIM_PATCH),
}


def norm(text):
    return ''.join(unicodedata.normalize('NFKC', text or '').split()).casefold()


def entity_key(game, etype, sid):
    return '%s:%s:%s' % (game, ETYPE_LETTER[etype], sid)


def key_of(game, etype, sid):
    """阵容 key 已是 game:l:<hash>，不再二次加前缀；其余实体按 game:etype:sid。"""
    sid = str(sid)
    if etype == 'lineup' and sid.startswith(game + ':l:'):
        return sid
    return entity_key(game, etype, sid)


def _read(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


class NameIndex:
    def __init__(self, root=ROOT):
        self.root = root
        self._tables = {}
        self._aliases = None
        self._whitelist = None

    def spec(self, game, etype):
        return TABLE[(game, etype)]

    def patch_of(self, game, etype):
        return self.spec(game, etype)[3]

    def is_current(self, game, etype):
        return self.patch_of(game, etype) == CURRENT[game]

    def table(self, game, etype):
        key = (game, etype)
        if key not in self._tables:
            sub, fname, keycol, _ = self.spec(game, etype)
            path = os.path.join(self.root, 'store', sub, fname)
            if not os.path.exists(path):
                raise FileNotFoundError(
                    'dim table missing for %s/%s: %s' % (game, etype, os.path.relpath(path, self.root)))
            self._tables[key] = (keycol, _read(path))
        return self._tables[key]

    def keycol(self, game, etype):
        return self.spec(game, etype)[2]

    def entities(self, game, etype):
        keycol, rows = self.table(game, etype)
        return {str(r[keycol]): r for r in rows}

    def aliases(self):
        if self._aliases is None:
            path = os.path.join(self.root, 'store', 'dim_v2', 'dim_alias.csv')
            self._aliases = _read(path) if os.path.exists(path) else []
        return self._aliases

    def whitelist(self):
        if self._whitelist is None:
            path = os.path.join(self.root, 'store', 'dim_v2', 'name_1n_whitelist.csv')
            self._whitelist = _read(path) if os.path.exists(path) else []
        return self._whitelist

    def _display_name(self, row):
        return row.get('name') if 'name' in row else row.get('lineup_name', '')

    def name_hits(self, game, etype, text):
        keycol, rows = self.table(game, etype)
        target = norm(text)
        out = []
        for r in rows:
            if r.get('is_primary') == '0':
                continue
            # 阵容表显示名列是 lineup_name；空名不参与解析，避免空串命中全部榜单独有实体
            name = r.get('name') if 'name' in r else r.get('lineup_name', '')
            if name and norm(name) == target:
                out.append(r)
        return out

    def _allow_1n(self, game, etype, text, ids):
        t = norm(text)
        for w in self.whitelist():
            if (w.get('game') == game and w.get('etype') == etype
                    and w.get('status', 'active') == 'active'
                    and w.get('name_norm') == t):
                allowed = {x for x in (w.get('allowed_sids') or '').split('|') if x}
                return allowed == set(ids)
        return False

    def resolve(self, game, etype, text):
        """返回 {status, ids, keys, name, patch}；永不猜测。"""
        t = norm(text)
        acts = [a for a in self.aliases()
                if a.get('game') == game and a.get('etype') == etype
                and a.get('status') == 'active' and a.get('alias_norm') == t]
        keycol = self.keycol(game, etype)
        patch = self.patch_of(game, etype)
        if len(acts) == 1:
            sid = str(acts[0]['sid'])
            ent = self.entities(game, etype).get(sid)
            if ent is None:
                return {'status': 'alias_broken', 'ids': [], 'keys': [], 'patch': patch,
                        'note': 'alias points to missing %s %s' % (etype, sid)}
            return {'status': 'alias', 'ids': [sid], 'patch': patch,
                    'keys': [key_of(game, etype, sid)], 'name': self._display_name(ent)}
        if len(acts) > 1:
            return {'status': 'ambiguous_alias', 'ids': [], 'keys': [], 'patch': patch,
                    'note': 'multiple active alias rows for %r' % text}
        hits = self.name_hits(game, etype, text)
        ids = [str(h[keycol]) for h in hits]
        if len(hits) == 1:
            return {'status': 'name', 'ids': ids, 'patch': patch,
                    'keys': [key_of(game, etype, ids[0])], 'name': self._display_name(hits[0])}
        if len(hits) > 1:
            if etype == 'augment' and self._allow_1n(game, etype, text, ids):
                return {'status': 'name_1n', 'ids': ids, 'patch': patch,
                        'keys': [key_of(game, etype, i) for i in ids],
                        'name': self._display_name(hits[0])}
            return {'status': 'ambiguous', 'ids': ids, 'patch': patch,
                    'keys': [key_of(game, etype, i) for i in ids],
                    'note': 'multiple %s entities share the name, use id' % etype}
        return {'status': 'not_found', 'ids': [], 'keys': [], 'patch': patch}


if __name__ == '__main__':
    idx = NameIndex()
    for case in [('tft', 'item', 'Ionic Spark'), ('jjc', 'item', 'Ionic Spark'),
                 ('jjc', 'unit', '伊莉丝'), ('tft', 'augment', '盲盒')]:
        print(case, '->', idx.resolve(*case))
