#!/usr/bin/env python3
"""第 1 层：公告入口与版本对齐。

统一输出字段：
  source, url, fetched_at, patch_label, parent_patch, published_at,
  raw_text, html_hash, hotfix, game

规则：
- 普通公告从标题/元数据抽取版本号（如 19.2 / 19.19.3），patch_label 即该版本。
- 热更（hotfix）没有版本号时，按 published_at 对齐到 patch 日历里的父 patch：
  * TFT 使用 config.json 的 patch_calendar_ts（CST）；
  * JJC 使用 adapter 配置的当前版本；
  然后 patch_label 记为 "<parent>-hotfix"，parent_patch 记为父版本，hotfix=true。
- 抓取不要求全自动：默认读取本地 fixture；固定 URL 只作元数据记录，
  需要联网时显式传 allow_network=True。
"""
import datetime
import hashlib
import json
import os
import re
import urllib.request
from dataclasses import dataclass, asdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DEFAULT_FIXTURE_DIR = os.path.join(ROOT, 'tests', 'fixtures', 'hotfix')
CST = datetime.timezone(datetime.timedelta(hours=8))

PATCH_RE = re.compile(r'\b(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?[a-z]?)\b', re.I)
HOTFIX_RE = re.compile(r'\bhotfix\b|热更新|热补丁|热修复|紧急更新', re.I)


@dataclass
class Announcement:
    source: str
    url: str
    fetched_at: str
    patch_label: str
    parent_patch: str
    published_at: str
    raw_text: str
    html_hash: str
    hotfix: bool
    game: str

    def to_dict(self):
        return asdict(self)


def _parse_dt(value):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def _now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def parse_fixture_meta(raw_text):
    """读取 fixture 头部的 '# Key: value' 元数据（只认注释行）。"""
    meta = {}
    for line in raw_text.splitlines():
        m = re.match(r'^#\s*([A-Za-z_]+)\s*:\s*(.*?)\s*$', line)
        if m:
            meta[m.group(1).strip().lower()] = m.group(2).strip()
    return meta


def load_patch_calendar(root=ROOT):
    path = os.path.join(root, 'config.json')
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        cfg = json.load(f)
    out = []
    for item in cfg.get('patch_calendar_ts') or []:
        dt = _parse_dt(item.get('start_cst'))
        if dt is not None:
            out.append({'patch': item.get('patch'), 'start': dt})
    out.sort(key=lambda x: x['start'])
    return out


def resolve_parent_patch(game, published_at, calendar=None, default_parent_patch=None, root=ROOT):
    """热更无版本号时，按 published_at 找父 patch；找不到才用 adapter 默认版本。"""
    if game == 'tft':
        cal = calendar if calendar is not None else load_patch_calendar(root)
    else:
        cal = calendar or []
    normalized = []
    for item in cal:
        start = item.get('start') if isinstance(item, dict) else None
        if isinstance(start, str):
            start = _parse_dt(start)
        if start is not None:
            normalized.append({'patch': item.get('patch'), 'start': start})
    normalized.sort(key=lambda x: x['start'])
    dt = _parse_dt(published_at)
    if dt is not None:
        candidates = [c for c in normalized if c['start'] <= dt]
        if candidates:
            return candidates[-1]['patch']
    return default_parent_patch


def detect_patch_label(title, explicit=None):
    if explicit:
        return str(explicit).strip()
    if not title:
        return None
    m = PATCH_RE.search(title)
    return m.group(1) if m else None


def align_version(game, title, published_at, *, patch_label=None, parent_patch=None,
                  hotfix=None, calendar=None, default_parent_patch=None, root=ROOT):
    """版本对齐纯函数，返回 (patch_label, parent_patch, hotfix)。"""
    meta_hotfix = bool(hotfix)
    if hotfix is None:
        meta_hotfix = bool(HOTFIX_RE.search(title or ''))
    detected = detect_patch_label(title, explicit=patch_label)
    if meta_hotfix:
        if detected:
            return detected, (parent_patch or detected), True
        parent = parent_patch or resolve_parent_patch(
            game, published_at, calendar=calendar,
            default_parent_patch=default_parent_patch, root=root)
        label = '%s-hotfix' % parent if parent else 'hotfix'
        return label, parent, True
    return detected, (parent_patch or None), False


class SourceAdapter:
    """source adapter 基类：读取 fixture（或显式允许时抓 URL）并统一输出。"""

    source_id = 'base'
    game = 'tft'
    default_url = ''
    default_fixture = None
    default_parent_patch = None

    def __init__(self, fixture_path=None, url=None, fixture_dir=None,
                 root=ROOT, allow_network=False):
        self.root = root
        self.fixture_dir = fixture_dir or os.path.join(root, 'tests', 'fixtures', 'hotfix')
        self.fixture_path = fixture_path if fixture_path is not None else self.default_fixture
        self.url = url or self.default_url
        self.allow_network = allow_network

    def _resolve_fixture_path(self, fixture_path=None):
        p = fixture_path if fixture_path is not None else self.fixture_path
        if not p:
            return None
        if os.path.isabs(p) or os.path.exists(p):
            return p
        return os.path.join(self.fixture_dir, p)

    def load_bytes(self, fixture_path=None):
        path = self._resolve_fixture_path(fixture_path)
        if path and os.path.exists(path):
            with open(path, 'rb') as f:
                return f.read()
        if self.allow_network and self.url:
            req = urllib.request.Request(self.url, headers={'User-Agent': 'tft-harness-hotfix/1.0'})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.read()
        raise FileNotFoundError('fixture not found: %r; 默认不联网，可显式 allow_network=True' % path)

    def fetch(self, *, fixture_path=None, url=None, fetched_at=None, published_at=None,
              title=None, patch_label=None, parent_patch=None, hotfix=None,
              calendar=None, root=None):
        raw_bytes = self.load_bytes(fixture_path)
        raw_text = raw_bytes.decode('utf-8-sig')
        meta = parse_fixture_meta(raw_text)
        eff_url = url or meta.get('url') or self.url
        eff_published = published_at or meta.get('published') or meta.get('published_at')
        eff_title = title or meta.get('title') or ''
        if hotfix is None and 'hotfix' in meta:
            hotfix = meta.get('hotfix', '').strip().lower() in ('1', 'true', 'yes', 'y', '是')
        eff_patch_label, eff_parent, eff_hotfix = align_version(
            self.game, eff_title, eff_published,
            patch_label=patch_label or meta.get('patch'),
            parent_patch=parent_patch,
            hotfix=hotfix,
            calendar=calendar,
            default_parent_patch=self.default_parent_patch,
            root=root or self.root)
        return Announcement(
            source=self.source_id,
            url=eff_url or '',
            fetched_at=fetched_at or _now_iso(),
            patch_label=eff_patch_label,
            parent_patch=eff_parent,
            published_at=eff_published,
            raw_text=raw_text,
            html_hash=_sha256_hex(raw_bytes),
            hotfix=eff_hotfix,
            game=self.game,
        ).to_dict()


class OfficialENAdapter(SourceAdapter):
    """官方英文公告（TFT）。"""
    source_id = 'official_en'
    game = 'tft'
    default_url = 'https://www.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-2-notes/'
    default_fixture = 'tft_patch_19_2_en.txt'


class OfficialCNADapter(SourceAdapter):
    """国服公告（TFT）。"""
    source_id = 'official_cn'
    game = 'tft'
    default_url = 'https://lol.qq.com/gicp/news/662/fixture-19-2.html'
    default_fixture = 'tft_patch_19_2_cn.txt'


class ZhangMengJJCAdapter(SourceAdapter):
    """掌盟 / 金铲铲公告（JJC）。"""
    source_id = 'zhangmeng_jjc'
    game = 'jjc'
    default_url = 'https://jcc.qq.com/web/detail.html?id=fixture-hotfix'
    default_fixture = 'jjc_hotfix_19_19_3_zh.txt'
    default_parent_patch = '19.19.3'


ADAPTERS = {
    'official_en': OfficialENAdapter,
    'official_cn': OfficialCNADapter,
    'zhangmeng_jjc': ZhangMengJJCAdapter,
}

DEFAULT_FIXTURE_SPECS = [
    (OfficialENAdapter, 'tft_patch_19_2_en.txt'),
    (OfficialENAdapter, 'tft_hotfix_19_2_en.txt'),
    (OfficialCNADapter, 'tft_patch_19_2_cn.txt'),
    (ZhangMengJJCAdapter, 'jjc_hotfix_19_19_3_zh.txt'),
]


def announcement_patch_key(ann):
    """输出 diff 用的带前缀 patch，如 tft:19.2 / jjc:19.19.3。"""
    base = ann.get('parent_patch') or ann.get('patch_label') or ''
    if base.endswith('-hotfix'):
        base = base[:-len('-hotfix')]
    if not base:
        return None
    return '%s:%s' % (ann.get('game', 'tft'), base)


def load_default_announcements(fixture_dir=None, root=ROOT, fetched_at=None):
    """按默认 fixture 列表加载全部公告（测试/示例共用）。"""
    fixture_dir = fixture_dir or os.path.join(root, 'tests', 'fixtures', 'hotfix')
    out = []
    for adapter_cls, fname in DEFAULT_FIXTURE_SPECS:
        adapter = adapter_cls(fixture_path=fname, fixture_dir=fixture_dir, root=root)
        out.append(adapter.fetch(fetched_at=fetched_at))
    return out


if __name__ == '__main__':
    for ann in load_default_announcements():
        print(ann['source'], ann['patch_label'], ann['parent_patch'], ann['hotfix'], ann['html_hash'][:12])
