"""发布前检查：交付物齐全、版本与日期钉死、manifest 哈希闭合。"""
import argparse, hashlib, json, os, sys
import patch_util
import patch_calendar_check
import leak_guard

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
R = os.path.join(ROOT, 'reports')


def _at_dt(at):
    """规范化为 CST 时刻；None 表示当前时刻。"""
    if at is None:
        return patch_util.datetime.datetime.now(patch_util.CST)
    dt = patch_util._parse_dt(at)
    if dt is None:
        raise SystemExit('RELEASE_FAIL bad_now %s' % at)
    return dt


def future_patches(root=ROOT, game=None, at=None):
    """尚未到生效时刻的 patch 列表（start_date/start_cst > at）。"""
    at_dt = _at_dt(at)
    cfg = patch_util._cfg(root)
    game = game or cfg.get('game', 'tft')
    out = []
    for r in patch_util.patch_rows(root, game):
        start = patch_util._row_start(r)
        if start is not None and start > at_dt:
            pid = r.get('patch_id') or ''
            prefix = game + ':'
            out.append(pid[len(prefix):] if pid.startswith(prefix) else pid)
    return out


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def version_meta(root=ROOT, at=None):
    """版本与赛季标识由 store patch 维表/配置解析，按当前生效时刻取，不在代码里写死。"""
    ver = patch_util.current_patch(root=root, at=_at_dt(at))
    slug = patch_util.season_slug(root=root, at=_at_dt(at))
    if not ver or not slug:
        raise SystemExit('RELEASE_FAIL version_meta_unresolved')
    return ver, slug


def check(root=ROOT, now=None):
    fails, oks = [], []
    R = os.path.join(root, 'reports')
    at = _at_dt(now)
    ver, slug = version_meta(root, at=at)
    future = future_patches(root, at=at)
    cal_fails = patch_calendar_check.check_calendar_sync(root=root)
    fails.extend(cal_fails)
    if not cal_fails:
        oks.append('calendar sources match')
    pages = ['index.html', 'quick.html', 'guide.html', '%s-stats.html' % slug,
             'lineups.html', 'lineups_detail.html', 'item_scores.html',
             'deviations.html', 'portal.html']
    for name in pages:
        p = os.path.join(R, name)
        if not os.path.exists(p):
            fails.append('missing ' + name); continue
        t = open(p, encoding='utf-8', errors='ignore').read()
        if ver not in t:
            # 未到生效时刻的 patch 页面：单独错误码（fail-closed，未上线不得发布）
            fut = [v for v in future if v in t]
            if fut:
                fails.append('prelaunch_version ' + name)
            else:
                fails.append('no_version ' + name)
            continue
        oks.append(name)
    for extra in ['jjc.html']:
        if not os.path.exists(os.path.join(R, extra)):
            fails.append('missing ' + extra)
        else:
            oks.append(extra)
    # 入口页链接闭合：每个本地 href 必须指向真实文件，避免发布断链
    import re
    pp = os.path.join(R, 'portal.html')
    if os.path.exists(pp):
        broken = []
        for href in re.findall(r'href="([^"#]+)"', open(pp, encoding='utf-8').read()):
            if href.startswith(('http://', 'https://', 'mailto:')):
                continue
            if not os.path.exists(os.path.normpath(os.path.join(R, href))):
                broken.append(href)
        if broken:
            fails.append('portal_broken_links %s' % ','.join(broken))
        else:
            oks.append('portal links closed')
    mf = os.path.join(root, 'manifest.json')
    if not os.path.exists(mf):
        fails.append('missing manifest')
    else:
        m = json.load(open(mf, encoding='utf-8'))
        files = m.get('files') if isinstance(m, dict) else m
        if isinstance(files, dict):
            pairs = [(rel, meta.get('sha256') if isinstance(meta, dict) else meta) for rel, meta in files.items()]
        else:
            pairs = [(it['path'], it.get('sha256')) for it in files]
        bad = 0
        for rel, h in pairs:
            p = os.path.join(root, rel)
            if not os.path.exists(p) or (h and sha(p) != h):
                bad += 1
        if bad:
            fails.append('manifest_mismatch %d/%d' % (bad, len(pairs)))
        else:
            oks.append('manifest %d files closed' % len(pairs))
    # fail-closed：切片哈希与假设哈希同源；d/q_current 可复算
    hp = os.path.join(root, 'eval', 'hypotheses.json')
    sp = os.path.join(root, 'eval', 'slice.json')
    H = None
    if not (os.path.exists(hp) and os.path.exists(sp)):
        fails.append('hypotheses_or_slice_missing')
    else:
        H = json.load(open(hp, encoding='utf-8'))
        hm = H.get('meta') or {}
        sl_sha = sha(sp)
        if not hm.get('slice_sha256'):
            fails.append('hypotheses_missing_slice_hash')
        elif hm['slice_sha256'] != sl_sha:
            fails.append('hypotheses_slice_hash_mismatch')
        else:
            oks.append('hypotheses slice same source %s' % sl_sha[:16])
        hyps = {k: v for k, v in H.items() if k != 'meta' and isinstance(v, dict)}
        miss = [k for k, v in hyps.items() if 'unit' not in v or 'verdict' not in v]
        if miss:
            fails.append('hypotheses_missing_unit %s' % ','.join(miss))
    qp = os.path.join(root, 'state', 'qbudget.json')
    if not os.path.exists(qp):
        fails.append('missing state/qbudget.json')
    elif H is not None:
        try:
            cfg = json.load(open(os.path.join(root, 'config.json'), encoding='utf-8'))
            st = cfg.get('stats') or {}
            r = int(st.get('r', 9)); lv = int(st.get('loss_budget_lv', 20))
            qt = float(st.get('q_target', 0.05))
            q = json.load(open(qp, encoding='utf-8'))
            hyps = {k: v for k, v in H.items() if k != 'meta' and isinstance(v, dict)}
            d = sum(1 for v in hyps.values() if v.get('verdict') == 'pass')
            qc = 0.0 if (lv <= 0 or d >= lv) else (1 - d / lv) / (r + 1 - d / lv)
            qc = round(qc, 4); qg = round(min(qt, qc), 4)
            if q.get('d') != d or q.get('q_current') != qc or q.get('q_gate') != qg:
                fails.append('qbudget_mismatch')
            elif (q.get('meta') or {}).get('slice_sha256') != (H.get('meta') or {}).get('slice_sha256'):
                fails.append('qbudget_slice_hash_mismatch')
            else:
                oks.append('qbudget d=%d q_current=%.4f q_gate=%.4f' % (d, qc, qg))
        except Exception as e:
            fails.append('qbudget_bad %s' % e)
    # LK-01 / D52 fail-closed：predictive/exposure 产物出现 last_round 或同义泄漏字段即失败
    lg_fails, lg_oks = leak_guard.check(root)
    fails.extend(lg_fails)
    oks.extend(lg_oks)
    return fails, oks


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--now', default=None, help='回放/演练用当前时刻（ISO8601，CST）')
    ap.add_argument('--root', default=ROOT)
    a = ap.parse_args(argv)
    fails, oks = check(a.root, now=a.now)
    print('RELEASE_OK' if not fails else 'RELEASE_FAIL', '|', '; '.join(oks + fails))
    if fails:
        sys.exit(1)


if __name__ == '__main__':
    main()
