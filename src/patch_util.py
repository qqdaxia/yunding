"""按 CST 时间戳判 patch，避免用 LA 日期把 19.2 上线后的 11 小时算进 19.1。

依据：19.2 首场可识别对局为 2026-12-16 05:00:37 CST；此前 04 时段无对局，05 时段为维护空窗。
"""
import csv, datetime, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
CST = datetime.timezone(datetime.timedelta(hours=8))
CAL = sorted((datetime.datetime.fromisoformat(x['start_cst']), x['patch']) for x in CFG['patch_calendar_ts'])


def patch_of(ts_ms):
    d = datetime.datetime.fromtimestamp(ts_ms / 1000, CST)
    return [p for s, p in CAL if d >= s][-1]


def _cfg(root):
    p = os.path.join(root, 'config.json')
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else CFG


def patch_rows(root=ROOT, game=None):
    """读取 store patch 维表；缺失时回退 config.patch_calendar_ts。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    p = os.path.join(root, 'store', 'dim_v2', 'patch_calendar.csv')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig', newline='') as f:
            rows = [r for r in csv.DictReader(f) if r.get('game') == game]
        if rows:
            return sorted(rows, key=lambda r: (r.get('start_date') or '', r.get('patch_id') or ''))
    return [{'game': game, 'patch_id': '%s:%s' % (game, x['patch']),
             'start_date': (x.get('start_cst') or '')[:10], 'season_label': ''}
            for x in cfg.get('patch_calendar_ts') or []]


def current_patch(root=ROOT, game=None):
    """当前生效 patch（去掉 game 前缀），来源 store patch 维表优先。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    rows = patch_rows(root, game)
    if not rows:
        return None
    pid = rows[-1].get('patch_id') or ''
    prefix = game + ':'
    return pid[len(prefix):] if pid.startswith(prefix) else pid


def season_slug(root=ROOT, game=None):
    """当前赛季标识（如 Set 19 -> set19），用于发布页文件名与检查。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    for r in reversed(patch_rows(root, game)):
        label = (r.get('season_label') or '').strip()
        if label:
            slug = re.sub(r'[^a-z0-9]+', '', label.lower())
            if slug:
                return slug
    return None
