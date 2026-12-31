# -*- coding: utf-8 -*-
"""D59：6 个 JJC 特殊单位的在售/商店口径排除清单（唯一代码来源）。

DEC 裁定（D59 = D35 处理方案 B 的「标注 + 排除」版）：18568–18573 在 19.19.3
官方七源 id/名 0 命中（证据 `state/d35_absence_evidence.json`），`is_shop` 本身
是维表内部字段、非官方字段。故：

- 保留行、保留现值（`is_shop`/`cost`/`unit_class` 一行都不改，不删行）；
- 降级为「非官方、不可用于任何在售/商店口径」；
- 任何按 `is_shop` / 费用 / 可购集合派生的统计，必须先过本模块的排除表。

用法：
    import shop_scope
    rows = shop_scope.shop_rows(unit_rows)         # 只留在售口径可用的行
    bad = shop_scope.violations(unit_rows)         # 供闸门 fail-closed
    meta = shop_scope.metadata()                   # 供证据/文档引用
"""

# 6 个特殊单位的 id（官方 19.19.3 七源 0 命中）
EXCLUDED_UNIT_IDS = ('18568', '18569', '18570', '18571', '18572', '18573')
EXCLUDED_UNIT_KEYS = frozenset('jjc:u:%s' % i for i in EXCLUDED_UNIT_IDS)
EXCLUDED_UNIT_NAMES = frozenset({'架子鼓', '手风琴', '班卓琴', '小号', '峡谷先锋', '科加斯'})

SCOPE_LABEL = '非官方、不可用于任何在售/商店口径'
RULE_ID = 'D59'
EVIDENCE = 'state/d35_absence_evidence.json'
SOURCE_NOTE = ('dim_v2 保留行与现值（is_shop=1、cost=1–5 不动）；'
               '任何在售/商店派生统计一律排除这 6 行。')


def _fields(item):
    """把 dict 行或标量统一成 (id, key, name) 三元组。

    dim_v2 单位表用 unit_id，官方棋子表用 chess_id，两者都覆盖。
    """
    if isinstance(item, dict):
        sid = item.get('unit_id') or item.get('chess_id') or item.get('id') or ''
        return str(sid), str(item.get('unit_key') or ''), str(item.get('name') or '')
    text = str(item)
    return text, text, text


def is_excluded(item):
    """id / unit_key / 名称 / 维表行，任一命中即视为在售口径不可用。"""
    sid, key, name = _fields(item)
    return (sid in EXCLUDED_UNIT_IDS or key in EXCLUDED_UNIT_KEYS
            or name in EXCLUDED_UNIT_NAMES)


def shop_rows(rows):
    """在售/商店口径的可用行：调用方不得再按 is_shop 自行过滤。"""
    return [r for r in rows if not is_excluded(r)]


def violations(rows):
    """返回仍在在售口径里的被排除行（正常应为空，用于 fail-closed 闸门）。"""
    return [r for r in rows if is_excluded(r)]


def scoped_count(rows, shop_only=True):
    """在售口径行数：先按 is_shop=1 取（可选），再套排除表。"""
    picked = [r for r in rows if not shop_only or str(r.get('is_shop')) == '1']
    return len(shop_rows(picked))


def metadata():
    """机器可读口径块，写进证据/检查输出，便于事后复核。"""
    return {
        'rule': RULE_ID,
        'scope': 'shop',
        'label': SCOPE_LABEL,
        'unit_ids': list(EXCLUDED_UNIT_IDS),
        'unit_keys': sorted(EXCLUDED_UNIT_KEYS),
        'unit_names': sorted(EXCLUDED_UNIT_NAMES),
        'data_changed': False,
        'evidence': EVIDENCE,
        'note': SOURCE_NOTE,
    }
