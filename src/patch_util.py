"""按 CST 时间戳判 patch，避免用 LA 日期把 19.2 上线后的 11 小时算进 19.1。

依据：19.2 首场可识别对局为 2026-12-16 05:00:37 CST；此前 04 时段无对局，05 时段为维护空窗。
"""
import datetime, json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
CST = datetime.timezone(datetime.timedelta(hours=8))
CAL = sorted((datetime.datetime.fromisoformat(x['start_cst']), x['patch']) for x in CFG['patch_calendar_ts'])


def patch_of(ts_ms):
    d = datetime.datetime.fromtimestamp(ts_ms / 1000, CST)
    return [p for s, p in CAL if d >= s][-1]
