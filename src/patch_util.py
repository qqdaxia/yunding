"""按 CST 时间戳判 patch，避免用 LA 日期把 19.2 上线后的 11 小时算进 19.1。

依据：19.2 首场可识别对局为 2026-12-16 05:00:37 CST；此前 04 时段无对局，05 时段为维护空窗。
"""
import csv, datetime, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
CST = datetime.timezone(datetime.timedelta(hours=8))
CAL = sorted((datetime.datetime.fromisoformat(x['start_cst']), x['patch']) for x in CFG['patch_calendar_ts'])


def _parse_dt(s):
    """解析 ISO8601/CST 时间；无时区按 CST。"""
    if isinstance(s, datetime.datetime):
        return s if s.tzinfo else s.replace(tzinfo=CST)
    s = (s or '').strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def patch_of(ts_ms, cal=None):
    """按给定日历（默认 CAL）把毫秒时间戳归到 patch；早于首项返回 None。"""
    cal = CAL if cal is None else cal
    d = datetime.datetime.fromtimestamp(ts_ms / 1000, CST)
    hit = [p for s, p in cal if d >= s]
    return hit[-1] if hit else None


def _cfg(root):
    p = os.path.join(root, 'config.json')
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else CFG


def patch_rows(root=ROOT, game=None):
    """读取 store patch 维表；缺失时回退 config.patch_calendar_ts。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    # config 中的精确生效时刻（CST），用于补足 patch 维表只有 DATE 的列
    cfg_ts = {}
    for x in cfg.get('patch_calendar_ts') or []:
        name = x.get('patch')
        if name and x.get('start_cst'):
            cfg_ts['%s:%s' % (game, name)] = x.get('start_cst')
    p = os.path.join(root, 'store', 'dim_v2', 'patch_calendar.csv')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig', newline='') as f:
            rows = [r for r in csv.DictReader(f) if r.get('game') == game]
        if rows:
            for r in rows:
                pid = r.get('patch_id') or ''
                if not r.get('start_cst') and pid in cfg_ts:
                    r['start_cst'] = cfg_ts[pid]
            return sorted(rows, key=lambda r: (r.get('start_date') or '', r.get('patch_id') or ''))
    return [{'game': game, 'patch_id': '%s:%s' % (game, x['patch']),
             'start_date': (x.get('start_cst') or '')[:10],
             'start_cst': x.get('start_cst') or '', 'season_label': ''}
            for x in cfg.get('patch_calendar_ts') or []]


def _row_start(row):
    """行生效时刻：优先精确 start_cst，其次 start_date 的 CST 00:00。"""
    dt = _parse_dt(row.get('start_cst'))
    if dt is not None:
        return dt
    d = (row.get('start_date') or '').strip()
    if not d:
        return None
    try:
        return datetime.datetime.fromisoformat(d).replace(tzinfo=CST)
    except Exception:
        return None


def current_patch(root=ROOT, game=None, at=None):
    """当前生效 patch（去掉 game 前缀）：按 start_date/start_cst <= at 取，默认 now。

    发布口径必须取“当前生效”的 patch，而不是日历末行；后者见 latest_patch()。
    """
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    at_dt = _parse_dt(at) if at is not None else datetime.datetime.now(CST)
    if at_dt is None:
        at_dt = datetime.datetime.now(CST)
    rows = patch_rows(root, game)
    eff = [r for r in rows if (_row_start(r) is not None and _row_start(r) <= at_dt)]
    if not eff:
        return None
    pid = eff[-1].get('patch_id') or ''
    prefix = game + ':'
    return pid[len(prefix):] if pid.startswith(prefix) else pid


def latest_patch(root=ROOT, game=None):
    """日历末行 patch（去掉 game 前缀）：只供“下一版准备”使用，不作发布口径。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    rows = patch_rows(root, game)
    if not rows:
        return None
    pid = rows[-1].get('patch_id') or ''
    prefix = game + ':'
    return pid[len(prefix):] if pid.startswith(prefix) else pid


def season_slug(root=ROOT, game=None, at=None):
    """当前赛季标识（如 Set 19 -> set19），随生效 patch 解析。"""
    cfg = _cfg(root)
    game = game or cfg.get('game', 'tft')
    rows = patch_rows(root, game)
    if at is not None:
        at_dt = _parse_dt(at)
        if at_dt is not None:
            rows = [r for r in rows if (_row_start(r) is not None and _row_start(r) <= at_dt)]
    else:
        now_dt = datetime.datetime.now(CST)
        rows = [r for r in rows if (_row_start(r) is not None and _row_start(r) <= now_dt)]
    for r in reversed(rows):
        label = (r.get('season_label') or '').strip()
        if label:
            slug = re.sub(r'[^a-z0-9]+', '', label.lower())
            if slug:
                return slug
    return None
