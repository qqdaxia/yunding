"""采集进度：按 CST 日期统计逐局入库量，区分官方主口径与待回填外站。"""
import datetime, json, os
import patch_util
from patch_util import patch_of

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw')
OUT = os.path.join(ROOT, 'reports', 'collect.html')
TARGET = 5600


CST = datetime.timezone(datetime.timedelta(hours=8))


def cst_date(ms):
    t = datetime.datetime.fromtimestamp(ms / 1000, CST)
    return t.strftime('%Y-%m-%d')


def current_patch_start():
    """当前生效 patch 的起算 CST 时刻（YYYY-MM-DD HH:MM），由 patch 日历解析。"""
    cur = patch_util.current_patch()
    for r in patch_util.patch_rows():
        pid = (r.get('patch_id') or '').split(':')[-1]
        if pid != cur:
            continue
        dt = patch_util._parse_dt(r.get('start_cst')) or patch_util._parse_dt(
            r.get('start_date'))
        if dt is not None:
            return dt.strftime('%Y-%m-%d %H:%M')
    return ''


def main():
    ms = json.load(open(os.path.join(RAW, 'matches.json'), encoding='utf-8'))
    ver = patch_util.current_patch() or '?'
    start_disp = current_patch_start()
    start_date = start_disp[:10]
    patch_start = start_date
    partial_day = start_date
    counts, c_patch = {}, {}
    for m in ms:
        ts = m['info']['game_datetime']
        d = cst_date(ts)
        counts[d] = counts.get(d, 0) + 1
        if patch_of(ts) == ver:
            c_patch[d] = c_patch.get(d, 0) + 1
    days = sorted(counts)
    patch_days = [d for d in days if d >= patch_start]
    n_patch = sum(c_patch.values())
    today_cst = cst_date(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    full_days = [d for d in patch_days if d < today_cst and d != partial_day]
    rate = (sum(c_patch.get(d, 0) for d in full_days) / len(full_days)) if full_days else 0
    left = max(0, TARGET - n_patch)
    eta = (left / rate) if rate > 0 else None
    runs = []
    rp = os.path.join(ROOT, 'state', 'collect_runs.jsonl')
    if os.path.exists(rp):
        for line in open(rp, encoding='utf-8'):
            try:
                runs.append(json.loads(line))
            except Exception:
                pass
    last = runs[-1] if runs else None
    main_n = None
    try:
        vj = json.load(open(os.path.join(ROOT, 'eval', 'verdict.json'), encoding='utf-8'))
        main_n = vj['gates']['G0_single_patch']['n_in_slice']
    except Exception:
        try:
            main_n = json.load(open(os.path.join(ROOT, 'eval', 'metrics.json'), encoding='utf-8'))['meta']['matches']
        except Exception:
            main_n = None
    ext_n = None if main_n is None else max(0, n_patch - main_n)
    eta_txt = '已达标（缺口 0）' if left == 0 else (f'{eta:.1f} 天' if eta else '待实测（无完整采集日）')
    rows = ''.join(f'<tr><td>{d}</td><td>{counts[d]}</td><td>{c_patch.get(d, 0)}</td></tr>' for d in days[-14:])
    doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>采集进度</title>
<style>body{{font-family:-apple-system,"PingFang SC",sans-serif;max-width:760px;margin:24px auto;padding:0 16px;line-height:1.7}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{border-bottom:1px solid #eee;padding:5px;text-align:left}}
.note{{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}}</style></head><body>
<h1>采集进度 · {ver}</h1>
<div class="note">按对局结束时间换算 CST（北京时间，UTC+8）日期统计。{ver} 从 {start_disp} CST 起算。</div>
<table><tbody>
<tr><td>{ver} 已入库（含外站）</td><td><b>{n_patch}</b> 局</td></tr>
<tr><td>其中官方主口径（CST）</td><td>{main_n if main_n is not None else '—'} 局</td></tr>
<tr><td>其中待回填外站</td><td>{ext_n if ext_n is not None else '—'} 局</td></tr>
<tr><td>发布线</td><td>{TARGET} 局</td></tr>
<tr><td>缺口</td><td>{left} 局</td></tr>
<tr><td>完整采集日均值</td><td>{rate:.0f} 局/天（{len(full_days)} 个完整日）</td></tr>
<tr><td>按当前速率 ETA</td><td>{eta_txt}</td></tr>
<tr><td>玩家池 / 已抓对局</td><td>{len(os.listdir(os.path.join(RAW, 'by_puuid')))} / {len(os.listdir(os.path.join(RAW, 'matches')))}</td></tr>
</tbody></table>
<h2>最近 14 天</h2>
<table><thead><tr><th>日期（CST）</th><th>全部对局</th><th>其中 {ver}</th></tr></thead><tbody>{rows}</tbody></table>
<div class="note">最近一次扩样：{json.dumps(last, ensure_ascii=False) if last else '尚无运行记录'}。ETA 只是按完整日外推，不是承诺；速率会随玩家池与限流变化。</div>
</body></html>"""
    open(OUT, 'w', encoding='utf-8').write(doc)
    print(f'collect n{ver}={n_patch} left={left} rate={rate:.0f}/day eta={eta_txt}')


if __name__ == '__main__':
    main()
