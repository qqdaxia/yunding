#!/usr/bin/env python3
"""第 2 层：字段级 diff 抽取。

覆盖四类：
  1) 技能倍率 / 蓝耗：ability.damage / ability.ap_ratio / mana.start / mana.max / mana
  2) 双抗 / 护盾 / 回血：armor / magic_resist / shield / heal
  3) 羁绊阈值：trait.breakpoint
  4) 装备属性：item.ability_power / item.attack_damage / item.attack_speed / item.armor ...

原则：
- 只抽原句里明确出现的 before/after（from X to Y / X → Y / 从 X 调整为 Y）。
- 抽不到就 parse_status=unparsed，保留 source_quote，before/after 置 null，禁止猜数值。
"""
import re

try:
    from . import impact, sources
except ImportError:  # 直接以脚本方式运行
    import impact
    import sources

NUM = r'-?\d+(?:\.\d+)?%?(?:\s*/\s*-?\d+(?:\.\d+)?%?)*'
FROM_TO_RE = re.compile(
    r'\bfrom\s+(?P<before>' + NUM + r')\s+(?:to|into|=>|->|→|⇒)\s+(?P<after>' + NUM + r')',
    re.I)
ARROW_RE = re.compile(
    r'(?P<before>' + NUM + r')\s*(?:=>|->|→|⇒)\s*(?P<after>' + NUM + r')')
CN_RE = re.compile(
    r'(?:从|由)\s*(?P<before>' + NUM + r')\s*'
    r'(?:调整为|调整至|调整到|改为|改至|改到|提升至|提升为|提升到|降低至|降低为|降低到|'
    r'下调至|下调为|下调到|上调至|上调为|上调到|变为)\s*(?P<after>' + NUM + r')')


def _clean_value(value):
    return re.sub(r'\s+', '', value) if value is not None else None


def parse_change_values(quote):
    for rx in (CN_RE, FROM_TO_RE, ARROW_RE):
        m = rx.search(quote)
        if m:
            return _clean_value(m.group('before')), _clean_value(m.group('after'))
    return None, None


def _mention_in_text(mention, text):
    m = (mention or '').strip()
    if not m:
        return False
    if re.search(r'[A-Za-z0-9]', m):
        pattern = r'(?<![A-Za-z0-9])' + re.escape(m) + r'(?![A-Za-z0-9])'
        return re.search(pattern, text, re.I) is not None
    return impact.norm(m) in impact.norm(text)


def find_entity_mention(quote, catalog):
    """返回 (mention, etypes, matched_by_catalog)。只做提及发现，不做权威映射。"""
    hits = []
    for entry in catalog or []:
        if _mention_in_text(entry.get('mention'), quote):
            hits.append(entry)
    if hits:
        max_len = max(len(entry.get('mention_norm') or impact.norm(entry.get('mention'))) for entry in hits)
        hits = [h for h in hits if len(h.get('mention_norm') or impact.norm(h.get('mention'))) == max_len]
        mention = hits[0]['mention']
        etypes = {h.get('etype') for h in hits if h.get('etype')}
        return mention, etypes, True
    m = re.match(r'^([^:：]{1,40})[:：]', quote)
    if m:
        return m.group(1).strip(), set(), False
    m = re.match(r"^([A-Z][A-Za-z' -]{2,30})\s+(?:has|have|is|are)\b", quote)
    if m:
        return m.group(1).strip(), set(), False
    return None, set(), False


def detect_field(quote, before, after, etypes):
    """返回 (field, etype_hint)；field 为 None 表示无法归类。"""
    q = quote.casefold()
    item_context = ('item' in etypes and not ({'unit', 'trait', 'augment'} & etypes))

    if any(k in q for k in ('breakpoint', 'threshold', '羁绊阈值', '档位', '阈值')):
        return 'trait.breakpoint', 'trait'

    if re.search(r'ability power|法术强度|法强', q):
        return 'item.ability_power', 'item'
    if re.search(r'attack damage|攻击力|物理加成', q):
        return 'item.attack_damage', 'item'
    if re.search(r'attack speed|攻击速度|攻速', q):
        return 'item.attack_speed', 'item'
    if re.search(r'critical strike chance|暴击几率|暴击率', q):
        return 'item.crit_chance', 'item'

    if re.search(r'starting mana|初始法力|起始法力', q):
        return 'mana.start', 'unit'
    if re.search(r'max mana|最大法力', q):
        return 'mana.max', 'unit'
    if re.search(r'\bmana\b|法力|蓝耗|蓝量', q):
        if '/' in (before or '') and '/' in (after or ''):
            return '__mana_split__', 'unit'
        if item_context:
            return 'item.mana', 'item'
        return 'mana', 'unit'

    if re.search(r'\bhealing\b|\bheal\b|治疗|回血', q):
        return ('item.heal' if item_context else 'heal'), ('item' if item_context else 'unit')
    if re.search(r'\bshield\b|护盾', q):
        return ('item.shield' if item_context else 'shield'), ('item' if item_context else 'unit')
    if re.search(r'\barmor\b|护甲', q):
        return ('item.armor' if item_context else 'armor'), ('item' if item_context else 'unit')
    if re.search(r'magic resist(?:ance)?|魔抗|魔法抗性', q):
        return ('item.magic_resist' if item_context else 'magic_resist'), ('item' if item_context else 'unit')

    if re.search(r'ability power ratio|ap ratio|法术加成|法强加成|倍率', q):
        return 'ability.ap_ratio', 'unit'
    if re.search(r'\bdamage\b|伤害', q):
        return 'ability.damage', 'unit'
    if re.search(r'\bhealth\b|生命值', q):
        return ('item.health' if item_context else 'health'), ('item' if item_context else 'unit')
    return None, None


def split_sentences(line):
    line = line.strip()
    if not line:
        return []
    parts = re.split(r'(?<=[.!?。！？])\s*(?=[A-Z\u4e00-\u9fff])', line)
    return [p.strip() for p in parts if p.strip()]


def iter_quotes(raw_text):
    """按行/句切公告原句，跳过 fixture 元数据注释与 markdown 标题。"""
    for raw_line in (raw_text or '').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        line = re.sub(r'^[-*•·]\s+', '', line)
        line = re.sub(r'^\d+[.)]\s+', '', line).strip()
        if not line:
            continue
        for sentence in split_sentences(line):
            if len(sentence) < 12 and ':' not in sentence and '：' not in sentence:
                continue
            yield sentence


def _base_record(ann, quote):
    return {
        'source': ann.get('source'),
        'source_url': ann.get('url'),
        'game': ann.get('game', 'tft'),
        'patch': sources.announcement_patch_key(ann),
        'patch_label': ann.get('patch_label'),
        'parent_patch': ann.get('parent_patch'),
        'hotfix': bool(ann.get('hotfix')),
        'source_quote': quote,
    }


def extract_diffs(announcement, catalog=None, root=None):
    """从一条公告抽取候选 diff（未做实体映射）。"""
    root = root or impact.ROOT
    game = announcement.get('game', 'tft')
    if catalog is None:
        catalog = impact.build_catalog(game=game, root=root)
    out = []
    for quote in iter_quotes(announcement.get('raw_text', '')):
        before, after = parse_change_values(quote)
        mention, etypes, catalog_hit = find_entity_mention(quote, catalog)
        field, etype_hint = detect_field(quote, before, after, etypes)

        base = _base_record(announcement, quote)
        base['entity_mention'] = mention
        base['entity_type'] = etype_hint

        if before is None or after is None or field is None:
            rec = dict(base)
            rec.update({
                'field': field or 'unknown',
                'before': None,
                'after': None,
                'confidence': 'low',
                'parse_status': 'unparsed',
            })
            out.append(rec)
            continue

        confidence = 'high' if catalog_hit else 'medium'
        if field == '__mana_split__':
            bparts = before.split('/')
            aparts = after.split('/')
            if len(bparts) == 2 and len(aparts) == 2:
                for fname, bv, av in (('mana.start', bparts[0], aparts[0]),
                                      ('mana.max', bparts[1], aparts[1])):
                    rec = dict(base)
                    rec.update({
                        'field': fname,
                        'before': bv,
                        'after': av,
                        'confidence': confidence,
                        'parse_status': 'parsed',
                    })
                    out.append(rec)
                continue
            field = 'mana'

        rec = dict(base)
        rec.update({
            'field': field,
            'before': before,
            'after': after,
            'confidence': confidence,
            'parse_status': 'parsed',
        })
        out.append(rec)
    return out


if __name__ == '__main__':
    anns = sources.load_default_announcements()
    for ann in anns:
        print('==', ann['source'], ann['patch_label'], ann['hotfix'])
        for d in extract_diffs(ann):
            print('  ', d['entity_mention'], d['field'], d['before'], '->', d['after'], d['parse_status'])
