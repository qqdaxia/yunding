"""带缓存的抓取：优先 httpx(HTTP/2)，失败回退 curl。

为什么必须 HTTP/2：wiki.leagueoflegends.com 对 HTTP/1.1 直接返回 403 挑战页，
同一 UA 用 HTTP/2 就是 200。curl 回退只为极端环境保底。
"""
import os, subprocess

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')


def get(url, path, min_bytes=10000, timeout=90):
    if os.path.exists(path) and os.path.getsize(path) >= min_bytes:
        return open(path, 'rb').read(), 'cache'
    data, how = None, ''
    try:
        import httpx
        with httpx.Client(http2=True, headers={'User-Agent': UA, 'Accept': 'text/html,application/json'},
                          timeout=timeout, follow_redirects=True) as c:
            r = c.get(url)
            r.raise_for_status()
            data, how = r.content, 'httpx:' + r.http_version
    except Exception:
        subprocess.run(['curl', '-sS', '--http2', '--compressed', '-A', UA, url,
                        '-o', path, '--max-time', str(timeout)], check=True)
        data, how = open(path, 'rb').read(), 'curl'
    if len(data) < min_bytes:
        raise RuntimeError('内容过短(%d) %s' % (len(data), url))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)
    return data, how
