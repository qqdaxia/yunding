#!/usr/bin/env python3
"""TFT 19.2 阵容主数据 + 官方编辑处方全量入模（P0-1 / P0-2）。

只新增表，不改 store/dim_v2 下任何现有表：
  store/dim_v2/dim_tft_lineup.csv                 阵容主数据（按核心单位集合签名去重）
  store/dim_v2/dim_tft_lineup_xwalk.csv           源 ID 桥（详情数字 id / 榜单 winlineup_*）
  store/dim_v2/dim_tft_lineup_member.csv          阵容成员（unit / trait，stage 区分）
  store/dim_v2/dim_tft_lineup_unit_alias.csv      阵容源里的单位别名登记（2 条 / 26 引用）
  store/dim_v2/fact_tft_lineup_guide.csv          处方主表（32 套）
  store/dim_v2/fact_tft_lineup_augment.csv        阵容 -> 强化（209）
  store/dim_v2/fact_tft_lineup_item_priority.csv  阵容 -> 装备（1,238）
  store/dim_v2/fact_tft_lineup_board.csv          阵容 -> 阶段 -> 4x7 棋盘格（979 格）
  store/dim_v2/fact_tft_lineup_search_rhythm.csv  阵容 -> 三段搜牌目标（664）

原始 JSON 先按 sha256 落 store/official/raw/gtimg_lineup_detail/，再解析；同一 sha 不重写。

用法：
  python3 src/build_tft_lineup_model.py              # 优先已有 raw，缺失才抓
  python3 src/build_tft_lineup_model.py --refresh    # 强制重新抓取并落新 sha
  python3 src/build_tft_lineup_model.py --raw PATH   # 指定本地 raw
"""
import argparse
import ast
import csv
import datetime
import hashlib
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DIM = os.path.join(ROOT, 'store', 'dim_v2')
OFF = os.path.join(ROOT, 'store', 'official')
RAW_DIR = os.path.join(OFF, 'raw', 'gtimg_lineup_detail')
RANK_CSV = os.path.join(OFF, 'tft_lineup_rank.csv')

PATCH = 'tft:19.2'
DETAIL_URL = ('https://game.gtimg.cn/images/lol/act/tftzlkauto/json/'
              'lineupJson/s19/6/lineup_detail_total.json')
RANK_URL = 'https://mlol.qt.qq.com/go/exploit/proxy#tft_lineup_rank'
PATCH_START = datetime.datetime(2026, 12, 16, 5, 0, 0,
                                tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
TZ = datetime.timezone(datetime.timedelta(hours=8))
SCHEMA_VERSION = 1

# 阵容详情里 2 个未对齐 dim 的 api name；只在解析层登记，不改现有 dim。
UNIT_ALIAS = {
    'DA_Seraphine19_Indie': 'DA_SeraphineIndie19',
    'DA_19_Ahri': 'DA_Ahri19',
}

# stage 标签 -> 原始字段 / 事实表 stage_level
STAGES = [
    ('l6', 6, 'hero_location_l6'),
    ('l8', 8, 'hero_location_l8'),
    ('l9', 9, 'hero_location_l9'),
    ('final', 0, 'hero_location'),
]

DIM_LINEUP_FIELDS = [
    'game', 'lineup_key', 'lineup_name', 'patch_id', 'level_final', 'level_early',
    'level_mid', 'rhythm_tag', 'quality_editorial', 'source_id', 'evidence_level',
    'first_seen_at', 'last_seen_at', 'src_url', 'src_sha256', 'status', 'quality_flags',
]
XWALK_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'source_lineup_id', 'match_method',
    'confidence', 'note',
]
MEMBER_FIELDS = [
    'patch_id', 'lineup_key', 'member_kind', 'member_key', 'member_role', 'stage',
    'ord', 'source_id',
]
ALIAS_FIELDS = [
    'game', 'patch_id', 'raw_api_name', 'unit_key', 'ref_n', 'stages',
    'source_id', 'note', 'captured_at',
]
GUIDE_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'need_level_early', 'need_level_mid',
    'need_level_final', 'early_round', 'metaphase_round', 'rhythm_tag', 'd_time_text',
    'early_info_text', 'equipment_info_text', 'location_info_text', 'enemy_info_text',
    'hex_info_text', 'equipment_order_raw', 'augment_recomm_raw', 'augment_replace_raw',
    'simulator_edition', 'edition', 'rel_time', 'update_time', 'created_pre_patch',
    'evidence_level', 'captured_at', 'src_sha256', 'src_url', 'schema_version',
    'quality_flags',
]
AUGMENT_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'guide_revision', 'kind', 'rank',
    'augment_key', 'raw_api_name', 'captured_at',
]
ITEM_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'guide_revision', 'scope', 'stage_level',
    'unit_key', 'rank', 'item_key', 'raw_api_name', 'captured_at',
]
BOARD_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'guide_revision', 'stage_level', 'cell_row',
    'cell_col', 'slot_kind', 'unit_key', 'star', 'equipment_keys', 'is_carry',
    'raw_hero_id', 'raw_chess_id', 'captured_at',
]
SEARCH_FIELDS = [
    'patch_id', 'lineup_key', 'source_id', 'guide_revision', 'phase_no', 'phase_level',
    'phase_level_source', 'seq', 'unit_key', 'is_new', 'board_match', 'captured_at',
]


def now_iso():
    return datetime.datetime.now(TZ).isoformat(timespec='seconds')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, '') for k in fields})
    return len(rows)


def parse_dt(text, fallback=None):
    text = (text or '').strip()
    if not text:
        return fallback
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.datetime.strptime(text, fmt).replace(tzinfo=TZ)
        except ValueError:
            pass
    return fallback


def iso(dt):
    return dt.isoformat(timespec='seconds') if dt else ''


def split_csv(text):
    if not text:
        return []
    if isinstance(text, list):
        return [str(x).strip() for x in text if str(x).strip()]
    return [x.strip() for x in str(text).split(',') if x.strip()]


def key_for_units(unit_apis):
    """阵容键 = 核心单位集合签名；名称/源 id/等级/主C 都不进键。"""
    body = '\n'.join(sorted(set(unit_apis)))
    return 'tft:l:' + hashlib.sha1(body.encode('utf-8')).hexdigest()[:12]


def fetch_detail():
    import urllib.request
    req = urllib.request.Request(DETAIL_URL, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def load_raw(refresh=False, raw_path=None):
    """返回 (payload, meta)。优先已有 raw，缺失/--refresh 才抓。"""
    os.makedirs(RAW_DIR, exist_ok=True)
    meta_path = os.path.join(RAW_DIR, '_meta.json')
    meta = {'source_id': 'gtimg_lineup_detail', 'url': DETAIL_URL, 'versions': []}
    if os.path.exists(meta_path):
        try:
            meta = json.load(open(meta_path, encoding='utf-8'))
        except Exception:
            pass

    data = None
    if raw_path:
        data = open(raw_path, 'rb').read()
        origin = os.path.abspath(raw_path)
    elif refresh:
        try:
            data = fetch_detail()
            origin = DETAIL_URL
        except Exception as exc:  # noqa: BLE001
            files = sorted(
                (os.path.join(RAW_DIR, f) for f in os.listdir(RAW_DIR)
                 if f.startswith('lineup_detail_total.') and f.endswith('.json')),
                key=os.path.getmtime, reverse=True)
            if not files:
                raise
            data = open(files[0], 'rb').read()
            origin = files[0]
            print('WARN refresh failed (%s), fallback to cached %s' % (exc, files[0]))
    else:
        files = sorted(
            (os.path.join(RAW_DIR, f) for f in os.listdir(RAW_DIR)
             if f.startswith('lineup_detail_total.') and f.endswith('.json')),
            key=os.path.getmtime, reverse=True)
        if files:
            data = open(files[0], 'rb').read()
            origin = files[0]
        else:
            data = fetch_detail()
            origin = DETAIL_URL

    digest = sha256(data)
    target = os.path.join(RAW_DIR, 'lineup_detail_total.%s.json' % digest)
    if not os.path.exists(target):
        with open(target, 'wb') as f:
            f.write(data)

    payload = json.loads(data.decode('utf-8'))
    items = payload['lineup_list'] if isinstance(payload, dict) else payload
    prior = next((v for v in meta.get('versions', []) if v.get('sha256') == digest), None)
    captured = (prior or {}).get('captured_at') or now_iso()
    entry = {
        'sha256': digest, 'bytes': len(data), 'origin': origin,
        'captured_at': captured, 'sets': len(items),
        'simulator_edition': sorted({str(x.get('simulator_edition')) for x in items}),
        'edition': sorted({str(x.get('edition')) for x in items}),
        'rel_time': sorted({str(x.get('rel_time')) for x in items}),
    }
    versions = [v for v in meta.get('versions', []) if v.get('sha256') != digest]
    versions.append(entry)
    versions.sort(key=lambda v: v.get('captured_at', ''))
    meta.update({'source_id': 'gtimg_open.lineup_detail', 'url': DETAIL_URL,
                 'latest_sha256': digest, 'versions': versions})
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return payload, entry


def parse_rank_lineup(text):
    try:
        return json.loads(text)
    except Exception:
        return ast.literal_eval(text)


def load_dims():
    units = read_csv(os.path.join(DIM, 'dim_tft_unit.csv'))
    items = read_csv(os.path.join(DIM, 'dim_tft_item.csv'))
    augments = read_csv(os.path.join(DIM, 'dim_tft_augment.csv'))
    traits = read_csv(os.path.join(DIM, 'dim_tft_trait.csv'))
    return {
        'units': units,
        'unit_by_api': {r['name_en']: r for r in units},
        'unit_by_id': {str(r['unit_id']): r for r in units},
        'items': items,
        'item_by_api': {r['api_name']: r for r in items},
        'augments': augments,
        'aug_by_api': {r['api_name']: r for r in augments},
        'traits': traits,
        'trait_by_api': {r['api_name']: r for r in traits},
        'trait_by_id': {str(r['trait_id']): r for r in traits},
    }


def resolve_unit_api(raw, dims, alias_stats, stage):
    api = UNIT_ALIAS.get(raw, raw)
    row = dims['unit_by_api'].get(api)
    if api != raw:
        s = alias_stats.setdefault(raw, {'unit_key': row['unit_key'] if row else '',
                                         'ref_n': 0, 'stages': {}})
        s['ref_n'] += 1
        s['stages'][stage] = s['stages'].get(stage, 0) + 1
    return api, row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--refresh', action='store_true', help='强制重新抓取 raw')
    ap.add_argument('--raw', help='指定本地 raw JSON')
    args = ap.parse_args()

    existing_dim = [
        'dim_tft_unit.csv', 'dim_tft_trait.csv', 'dim_tft_item.csv', 'dim_tft_augment.csv',
        'dim_tft_unit_xwalk.csv', 'dim_alias.csv', 'dim_game.csv', 'name_1n_whitelist.csv',
    ]
    existing_hashes = {}
    for name in existing_dim:
        p = os.path.join(DIM, name)
        if os.path.exists(p):
            existing_hashes[name] = sha256(open(p, 'rb').read())

    dims = load_dims()
    payload, raw_meta = load_raw(args.refresh, args.raw)
    items = payload['lineup_list'] if isinstance(payload, dict) else payload
    if len(items) != 32:
        print('WARN sets=%d (expected 32)' % len(items))

    rel_times = {str(it.get('rel_time')) for it in items}
    sim_editions = {str(it.get('simulator_edition')) for it in items}
    editions = {str(it.get('edition')) for it in items}
    bad_version = []
    for it in items:
        det = json.loads(it['detail'], strict=False)
        rt = parse_dt(it.get('rel_time'))
        if str(it.get('simulator_edition')) != '16.24':
            bad_version.append('%s simulator_edition=%s' % (it.get('id'), it.get('simulator_edition')))
        if str(it.get('edition')) != '340':
            bad_version.append('%s edition=%s' % (it.get('id'), it.get('edition')))
        if rt is None or rt < PATCH_START:
            bad_version.append('%s rel_time=%s' % (it.get('id'), it.get('rel_time')))
    if bad_version:
        print('REJECT version gate: %s' % bad_version[:5])
        return 2

    captured_at = raw_meta['captured_at']

    # ---------------- 解析 32 套详情 ----------------
    detail_meta = {}
    alias_stats = {}
    guide_rows = []
    augment_rows = []
    item_rows = []
    board_rows = []
    search_rows = []
    member_rows = []
    detail_ref = {'augment': 0, 'item': 0, 'search': 0}

    for it in items:
        det = json.loads(it['detail'], strict=False)
        src_id = str(it.get('id'))
        name = (det.get('line_name') or '').strip()
        update_time = parse_dt(it.get('update_time'))
        rel_time = parse_dt(it.get('rel_time'), PATCH_START)
        revision = iso(update_time)
        quality = str(it.get('quality') or '').strip()

        boards = {}
        for stage, level, fld in STAGES:
            slots = []
            for h in (det.get(fld) or []):
                raw_id = h.get('hero_id') or h.get('chess_id') or ''
                api, urow = resolve_unit_api(raw_id, dims, alias_stats, stage)
                loc = str(h.get('location') or '')
                m = re.match(r'^(\d+),(\d+)$', loc)
                if not m:
                    raise ValueError('%s %s bad location %r' % (src_id, stage, loc))
                eq = split_csv(h.get('equipment_id'))
                slots.append({
                    'stage': stage, 'level': level, 'raw_api': raw_id, 'api': api,
                    'unit_key': urow['unit_key'] if urow else '',
                    'row': int(m.group(1)), 'col': int(m.group(2)),
                    'star': int(h.get('numStar') or 1),
                    'slot_kind': 'hero' if h.get('chess_type') == 'hero' else (
                        'pet' if h.get('chess_type') == 'pet' else 'summon'),
                    'equipment': eq,
                    'is_carry': bool(h.get('is_carry_hero')),
                })
            if len({(s['row'], s['col']) for s in slots}) != len(slots):
                raise ValueError('%s %s duplicate cell' % (src_id, stage))
            boards[stage] = slots

        core_apis = [s['api'] for s in boards['final'] if s['slot_kind'] == 'hero']
        key = key_for_units(core_apis)
        if key in detail_meta:
            raise ValueError('detail signature collision %s / %s' % (key, src_id))

        # 三段搜牌
        rhythm = det.get('search_card_rhythm') or []
        if len(rhythm) != 3:
            raise ValueError('%s search_card_rhythm len=%d' % (src_id, len(rhythm)))
        for phase_no, seg in enumerate(rhythm, start=1):
            stage = {1: 'l6', 2: 'l8', 3: 'l9'}[phase_no]
            phase_level = {1: 6, 2: 8, 3: 9}[phase_no]
            board_set = {s['unit_key'] for s in boards[stage]}
            search_units = set()
            phase_start = len(search_rows)
            for seq, x in enumerate(seg, start=1):
                raw = str(x.get('id'))
                urow = dims['unit_by_id'].get(raw)
                uk = urow['unit_key'] if urow else ''
                search_units.add(uk)
                detail_ref['search'] += 1
                search_rows.append({
                    'patch_id': PATCH, 'lineup_key': key,
                    'source_id': 'gtimg_lineup_detail', 'guide_revision': revision,
                    'phase_no': phase_no, 'phase_level': phase_level,
                    'phase_level_source': 'inferred', 'seq': seq, 'unit_key': uk,
                    'is_new': '1' if x.get('isNew') else '0',
                    'board_match': '', 'captured_at': captured_at,
                })
            if search_units == board_set:
                match = 'exact'
            elif search_units < board_set:
                match = 'subset'
            else:
                match = 'none'
            for r in search_rows[phase_start:]:
                r['board_match'] = match

        # 棋盘 + 成员
        for stage, level, fld in STAGES:
            for ordn, s in enumerate(boards[stage], start=1):
                board_rows.append({
                    'patch_id': PATCH, 'lineup_key': key,
                    'source_id': 'gtimg_lineup_detail', 'guide_revision': revision,
                    'stage_level': level, 'cell_row': s['row'], 'cell_col': s['col'],
                    'slot_kind': s['slot_kind'], 'unit_key': s['unit_key'],
                    'star': s['star'],
                    'equipment_keys': json.dumps(s['equipment'], ensure_ascii=False,
                                                 separators=(',', ':')),
                    'is_carry': '1' if s['is_carry'] else '0',
                    'raw_hero_id': s['raw_api'] if s['slot_kind'] != 'pet' else '',
                    'raw_chess_id': s['raw_api'] if s['slot_kind'] == 'pet' else '',
                    'captured_at': captured_at,
                })
                # 单位装备 -> item_priority(unit_build)
                for rank, raw_item in enumerate(s['equipment'], start=1):
                    irow = dims['item_by_api'].get(raw_item)
                    detail_ref['item'] += 1
                    item_rows.append({
                        'patch_id': PATCH, 'lineup_key': key,
                        'source_id': 'gtimg_lineup_detail', 'guide_revision': revision,
                        'scope': 'unit_build', 'stage_level': level,
                        'unit_key': s['unit_key'] or '-', 'rank': rank,
                        'item_key': irow['item_key'] if irow else '',
                        'raw_api_name': raw_item, 'captured_at': captured_at,
                    })

            # 成员：每阶段板面单位
            for ordn, s in enumerate(boards[stage], start=1):
                if stage == 'final':
                    role = 'carry' if s['is_carry'] else 'core'
                else:
                    role = 'core'
                member_rows.append({
                    'patch_id': PATCH, 'lineup_key': key, 'member_kind': 'unit',
                    'member_key': s['unit_key'], 'member_role': role,
                    'stage': stage, 'ord': ordn, 'source_id': 'gtimg_lineup_detail',
                })

        # 终局羁绊（官方 contact）
        final_units = {s['unit_key'] for s in boards['final']}
        ordn = len(boards['final'])
        trait_seen = set()
        for t in (det.get('contact') or []):
            raw = str(t.get('id') or '')
            trow = dims['trait_by_api'].get(raw) or dims['trait_by_id'].get(raw)
            if not trow:
                raise ValueError('%s contact trait unresolved %r' % (src_id, raw))
            if trow['trait_key'] in trait_seen:
                continue
            trait_seen.add(trow['trait_key'])
            ordn += 1
            member_rows.append({
                'patch_id': PATCH, 'lineup_key': key, 'member_kind': 'trait',
                'member_key': trow['trait_key'], 'member_role': 'core',
                'stage': 'final', 'ord': ordn, 'source_id': 'gtimg_lineup_detail',
            })

        # hero_replace -> flex（不得混进 core）
        flex_seen = set()
        for hr in (det.get('hero_replace') or []):
            for raw in split_csv(hr.get('replace_heros')):
                api, urow = resolve_unit_api(raw, dims, alias_stats, 'final')
                if not urow or urow['unit_key'] in final_units or urow['unit_key'] in flex_seen:
                    continue
                flex_seen.add(urow['unit_key'])
                ordn += 1
                member_rows.append({
                    'patch_id': PATCH, 'lineup_key': key, 'member_kind': 'unit',
                    'member_key': urow['unit_key'], 'member_role': 'flex',
                    'stage': 'final', 'ord': ordn, 'source_id': 'gtimg_lineup_detail',
                })

        # 装备顺序 / 主备装备
        eq_order = split_csv(det.get('equipment_order'))
        for rank, raw_item in enumerate(eq_order, start=1):
            irow = dims['item_by_api'].get(raw_item)
            detail_ref['item'] += 1
            item_rows.append({
                'patch_id': PATCH, 'lineup_key': key, 'source_id': 'gtimg_lineup_detail',
                'guide_revision': revision, 'scope': 'component_order', 'stage_level': 0,
                'unit_key': '-', 'rank': rank,
                'item_key': irow['item_key'] if irow else '',
                'raw_api_name': raw_item, 'captured_at': captured_at,
            })
        carry = det.get('carry_hero_equip_replace') or {}
        for scope, fld in (('carry_main', 'main'), ('carry_backup', 'backup')):
            for rank, raw_item in enumerate(split_csv(carry.get(fld)), start=1):
                irow = dims['item_by_api'].get(raw_item)
                detail_ref['item'] += 1
                item_rows.append({
                    'patch_id': PATCH, 'lineup_key': key,
                    'source_id': 'gtimg_lineup_detail', 'guide_revision': revision,
                    'scope': scope, 'stage_level': 0, 'unit_key': '-', 'rank': rank,
                    'item_key': irow['item_key'] if irow else '',
                    'raw_api_name': raw_item, 'captured_at': captured_at,
                })

        # 强化推荐 / 替换
        hb = det.get('hexbuff') or {}
        for kind, fld, cap in (('recommend', 'recomm', 3), ('replace', 'replace', 5)):
            for rank, raw in enumerate(split_csv(hb.get(fld)), start=1):
                arow = dims['aug_by_api'].get(raw)
                detail_ref['augment'] += 1
                augment_rows.append({
                    'patch_id': PATCH, 'lineup_key': key,
                    'source_id': 'gtimg_lineup_detail', 'guide_revision': revision,
                    'kind': kind, 'rank': rank,
                    'augment_key': arow['augment_key'] if arow else '',
                    'raw_api_name': raw, 'captured_at': captured_at,
                })

        flags = []
        if not (det.get('enemy_info') or '').strip():
            flags.append('enemy_info_empty')
        if not split_csv((det.get('hexbuff') or {}).get('replace')):
            flags.append('augment_replace_empty')
        if str(it.get('create_edition')) == '16.23':
            flags.append('created_pre_patch')
        if any(not re.match(r'^[1-7]-[1-7]$', str(det.get(f) or ''))
               for f in ('early_round', 'metaphase_round')):
            flags.append('round_format_bad')

        guide_rows.append({
            'patch_id': PATCH, 'lineup_key': key, 'source_id': 'gtimg_lineup_detail',
            'need_level_early': det.get('needLevel_early', ''),
            'need_level_mid': det.get('needLevel_middle', ''),
            'need_level_final': det.get('needLevel', ''),
            'early_round': det.get('early_round', ''),
            'metaphase_round': det.get('metaphase_round', ''),
            'rhythm_tag': '',
            'd_time_text': det.get('d_time', ''),
            'early_info_text': det.get('early_info', ''),
            'equipment_info_text': det.get('equipment_info', ''),
            'location_info_text': det.get('location_info', ''),
            'enemy_info_text': det.get('enemy_info', ''),
            'hex_info_text': det.get('hex_info', ''),
            'equipment_order_raw': det.get('equipment_order', ''),
            'augment_recomm_raw': hb.get('recomm', ''),
            'augment_replace_raw': hb.get('replace', ''),
            'simulator_edition': str(it.get('simulator_edition')),
            'edition': str(it.get('edition')),
            'rel_time': iso(rel_time), 'update_time': revision,
            'created_pre_patch': '1' if str(it.get('create_edition')) == '16.23' else '0',
            'evidence_level': 'official_editorial', 'captured_at': captured_at,
            'src_sha256': raw_meta['sha256'], 'src_url': DETAIL_URL,
            'schema_version': SCHEMA_VERSION, 'quality_flags': ';'.join(flags),
        })
        detail_meta[key] = {
            'source_lineup_id': src_id, 'name': name, 'quality': quality,
            'level_final': det.get('needLevel', ''),
            'level_early': det.get('needLevel_early', ''),
            'level_mid': det.get('needLevel_middle', ''),
            'update_time': revision, 'create_edition': it.get('create_edition'),
            'captured_at': captured_at, 'src_sha256': raw_meta['sha256'],
            'src_url': DETAIL_URL,
        }

    # ---------------- 解析 100 行榜单 ----------------
    rank_rows = read_csv(RANK_CSV) if os.path.exists(RANK_CSV) else []
    rank_sha = sha256(open(RANK_CSV, 'rb').read()) if os.path.exists(RANK_CSV) else ''
    rank_cap = datetime.datetime.fromtimestamp(os.path.getmtime(RANK_CSV), TZ) \
        if os.path.exists(RANK_CSV) else datetime.datetime.now(TZ)
    rank_groups = {}
    rank_entries = []
    for n, r in enumerate(rank_rows, start=1):
        lu = parse_rank_lineup(r['lineup'])
        apis = [UNIT_ALIAS.get(x, x) for x in (lu.get('chess_ids') or [])]
        key = key_for_units(apis)
        rank_entries.append({'row_no': n, 'key': key, 'source_lineup_id': str(r.get('id') or ''),
                             'level': r.get('final_level', ''), 'tier': r.get('tier', ''),
                             'tag': r.get('lineup_tag', '')})
        g = rank_groups.setdefault(key, {'levels': set(), 'tiers': set(), 'tags': set(),
                                         'ids': set(), 'rows': 0})
        g['levels'].add(str(r.get('final_level') or ''))
        g['tiers'].add(str(r.get('tier') or ''))
        g['tags'].add(str(r.get('lineup_tag') or ''))
        g['ids'].add(str(r.get('id') or ''))
        g['rows'] += 1

    # 同一源 id 复用：官方 winlineup_* 只编码羁绊/主C/等级，不唯一
    id_to_keys = {}
    for e in rank_entries:
        id_to_keys.setdefault(e['source_lineup_id'], set()).add(e['key'])

    # ---------------- dim_tft_lineup ----------------
    dim_rows = []
    all_keys = sorted(set(detail_meta) | set(rank_groups))
    for key in all_keys:
        dm = detail_meta.get(key)
        rg = rank_groups.get(key)
        flags = []
        if dm and rg:
            flags.append('detail_and_rank')
        if rg:
            levels = {x for x in rg['levels'] if x}
            tiers = {x for x in rg['tiers'] if x}
            tags = {x for x in rg['tags'] if x}
        else:
            levels, tiers, tags = set(), set(), set()
        if dm:
            level_final = dm['level_final']
            level_early = dm['level_early']
            level_mid = dm['level_mid']
            rhythm_tag = next(iter(tags)) if len(tags) == 1 else 'unknown'
            if len(tags) > 1:
                flags.append('rhythm_tag_conflict')
            if len(levels) > 1:
                flags.append('level_conflict')
        else:
            level_final = next(iter(levels)) if len(levels) == 1 else ''
            level_early = level_mid = ''
            rhythm_tag = next(iter(tags)) if len(tags) == 1 else ''
            if len(levels) > 1:
                flags.append('level_conflict')
            if len(tags) > 1:
                flags.append('rhythm_tag_conflict')
        if dm:
            quality = dm['quality']
        else:
            quality = next(iter(tiers)) if len(tiers) == 1 else ''
            if len(tiers) > 1:
                flags.append('quality_conflict')
        if dm and levels and str(level_final) not in levels:
            flags.append('rank_level_diff')
        caps = [x for x in (dm['captured_at'] if dm else '', iso(rank_cap) if rg else '') if x]
        dim_rows.append({
            'game': 'tft', 'lineup_key': key,
            'lineup_name': dm['name'] if dm else '',
            'patch_id': PATCH,
            'level_final': level_final, 'level_early': level_early, 'level_mid': level_mid,
            'rhythm_tag': rhythm_tag or 'unknown', 'quality_editorial': quality,
            'source_id': 'gtimg_lineup_detail' if dm else 'mlol_lineup_rank',
            'evidence_level': 'official_editorial',
            'first_seen_at': min(caps) if caps else captured_at,
            'last_seen_at': max(caps) if caps else captured_at,
            'src_url': dm['src_url'] if dm else RANK_URL,
            'src_sha256': dm['src_sha256'] if dm else rank_sha,
            'status': 'active', 'quality_flags': ';'.join(flags),
        })
    dim_rows.sort(key=lambda r: r['lineup_key'])

    # guide.rhythm_tag 与 dim 对齐
    dim_tag = {r['lineup_key']: r['rhythm_tag'] for r in dim_rows}
    for r in guide_rows:
        r['rhythm_tag'] = dim_tag.get(r['lineup_key'], 'unknown')

    # ---------------- xwalk ----------------
    detail_key_by_id = {m['source_lineup_id']: k for k, m in detail_meta.items()}
    xwalk_rows = []
    for key, m in sorted(detail_meta.items()):
        xwalk_rows.append({
            'patch_id': PATCH, 'lineup_key': key, 'source_id': 'gtimg_lineup_detail',
            'source_lineup_id': m['source_lineup_id'], 'match_method': 'id',
            'confidence': '1.000',
            'note': '详情数字 id -> 自身签名的阵容实体；键=core unit set sha1',
        })
    seen_pairs = set()
    for e in rank_entries:
        pair = (e['source_lineup_id'], e['key'])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        note = ('核心单位集合与详情实体完全相等' if e['key'] in detail_meta
                else '榜单独有签名实体')
        if len(id_to_keys.get(e['source_lineup_id'], ())) > 1:
            note += '；源 id 复用 %d 个 lineup_key（源缺陷）' % len(id_to_keys[e['source_lineup_id']])
        xwalk_rows.append({
            'patch_id': PATCH, 'lineup_key': e['key'], 'source_id': 'mlol_lineup_rank',
            'source_lineup_id': e['source_lineup_id'], 'match_method': 'signature',
            'confidence': '1.000', 'note': note,
        })
    xwalk_rows.sort(key=lambda r: (r['source_id'], r['source_lineup_id'], r['lineup_key']))

    # ---------------- 别名登记 ----------------
    alias_rows = []
    for raw, s in sorted(alias_stats.items()):
        alias_rows.append({
            'game': 'tft', 'patch_id': PATCH, 'raw_api_name': raw,
            'unit_key': s['unit_key'], 'ref_n': s['ref_n'],
            'stages': ';'.join('%s=%d' % (k, v) for k, v in sorted(s['stages'].items())),
            'source_id': 'gtimg_lineup_detail',
            'note': '解析层别名 -> %s；不改 dim_tft_unit' % UNIT_ALIAS.get(raw, ''),
            'captured_at': captured_at,
        })

    # ---------------- 排序并落表 ----------------
    guide_rows.sort(key=lambda r: r['lineup_key'])
    augment_rows.sort(key=lambda r: (r['lineup_key'], r['kind'], int(r['rank'])))
    item_rows.sort(key=lambda r: (r['lineup_key'], r['scope'], int(r['stage_level']),
                                  r['unit_key'], int(r['rank'])))
    board_rows.sort(key=lambda r: (r['lineup_key'], int(r['stage_level']),
                                   int(r['cell_row']), int(r['cell_col'])))
    search_rows.sort(key=lambda r: (r['lineup_key'], int(r['phase_no']), int(r['seq'])))
    member_rows.sort(key=lambda r: (r['lineup_key'], int({'l6': 0, 'l8': 1, 'l9': 2,
                                                         'final': 3}[r['stage']]),
                                    r['member_kind'], int(r['ord'])))

    counts = {
        'dim_tft_lineup': write_csv(os.path.join(DIM, 'dim_tft_lineup.csv'),
                                    DIM_LINEUP_FIELDS, dim_rows),
        'dim_tft_lineup_xwalk': write_csv(os.path.join(DIM, 'dim_tft_lineup_xwalk.csv'),
                                          XWALK_FIELDS, xwalk_rows),
        'dim_tft_lineup_member': write_csv(os.path.join(DIM, 'dim_tft_lineup_member.csv'),
                                           MEMBER_FIELDS, member_rows),
        'dim_tft_lineup_unit_alias': write_csv(
            os.path.join(DIM, 'dim_tft_lineup_unit_alias.csv'), ALIAS_FIELDS, alias_rows),
        'fact_tft_lineup_guide': write_csv(os.path.join(DIM, 'fact_tft_lineup_guide.csv'),
                                           GUIDE_FIELDS, guide_rows),
        'fact_tft_lineup_augment': write_csv(os.path.join(DIM, 'fact_tft_lineup_augment.csv'),
                                             AUGMENT_FIELDS, augment_rows),
        'fact_tft_lineup_item_priority': write_csv(
            os.path.join(DIM, 'fact_tft_lineup_item_priority.csv'), ITEM_FIELDS, item_rows),
        'fact_tft_lineup_board': write_csv(os.path.join(DIM, 'fact_tft_lineup_board.csv'),
                                           BOARD_FIELDS, board_rows),
        'fact_tft_lineup_search_rhythm': write_csv(
            os.path.join(DIM, 'fact_tft_lineup_search_rhythm.csv'), SEARCH_FIELDS, search_rows),
    }

    state = {
        'built_at': now_iso(), 'patch_id': PATCH, 'raw': raw_meta,
        'sets_detail': len(detail_meta), 'sets_rank_rows': len(rank_entries),
        'sets_rank_unique': len(rank_groups),
        'sets_union': len(all_keys),
        'source_refs': detail_ref,
        'table_rows': counts,
        'version_gate': {'simulator_edition': sorted(sim_editions),
                         'edition': sorted(editions), 'rel_time': sorted(rel_times)},
        'existing_dim_sha256': existing_hashes,
    }
    os.makedirs(os.path.join(ROOT, 'state'), exist_ok=True)
    with open(os.path.join(ROOT, 'state', 'lineup_model_build.json'), 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=1)

    print('raw sha256 %s (%d bytes, %d sets), captured_at %s' % (
        raw_meta['sha256'], raw_meta['bytes'], len(items), captured_at))
    print('detail sets %d | rank rows %d | rank unique %d | union %d' % (
        len(detail_meta), len(rank_entries), len(rank_groups), len(all_keys)))
    print('refs: augment %d / item %d / search %d' % (
        detail_ref['augment'], detail_ref['item'], detail_ref['search']))
    for k, v in counts.items():
        print('  %-32s %d' % (k, v))
    print('build -> state/lineup_model_build.json')
    return 0


if __name__ == '__main__':
    sys.exit(main())
