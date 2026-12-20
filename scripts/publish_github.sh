#!/usr/bin/env bash
# 将 live 工作区同步到公开仓库 qqdaxia/yunding，并自动提交推送。
# 用法：scripts/publish_github.sh [--dry-run] [--note "一句话摘要"]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIVE="$(cd "$ROOT/.." && pwd)"
PUB_DIR="$LIVE/_publish/yunding"
REPO_URL="https://github.com/qqdaxia/yunding.git"
TOKEN_FILE="$ROOT/state/github.token"
DRY_RUN=0
NOTE="daily pipeline"

usage() {
  cat <<'EOF'
用法: scripts/publish_github.sh [--dry-run] [--note "变更摘要"]
  --dry-run   只打印将提交的文件与变更摘要，不 commit、不 push
  --note      写入 CHANGELOG 的一句话摘要（默认 daily pipeline）
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --note)
      [ $# -ge 2 ] || { echo "ERROR: --note 缺少参数" >&2; exit 2; }
      NOTE="$2"; shift 2 ;;
    --note=*) NOTE="${1#--note=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: 未知参数 $1" >&2; usage >&2; exit 2 ;;
  esac
done

NOTE="$(printf '%s' "$NOTE" | tr '\n\r' '  ' | sed 's/|/\\|/g')"
TODAY="$(TZ=Asia/Shanghai date +%F)"

command -v git >/dev/null 2>&1 || { echo "ERROR: 需要 git" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: 需要 python3" >&2; exit 1; }

# 1) 准备发布工作树（从 GitHub 公开仓库 clone，不带凭据）
if [ ! -d "$PUB_DIR/.git" ]; then
  mkdir -p "$(dirname "$PUB_DIR")"
  echo "CLONE $REPO_URL -> $PUB_DIR"
  git clone --quiet "$REPO_URL" "$PUB_DIR"
fi
cd "$PUB_DIR"
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$REPO_URL"
else
  git remote add origin "$REPO_URL"
fi
# 确保 remote URL 不含 token
git remote set-url origin "$REPO_URL"

git fetch --quiet --prune origin
if git show-ref --quiet refs/heads/main; then
  git checkout --quiet main
else
  git checkout --quiet -b main origin/main
fi
git reset --quiet --hard origin/main
git clean --quiet -fd -e CHANGELOG.md

# 发布提交身份（未配置时使用本地默认身份）
if ! git config user.name >/dev/null 2>&1; then
  git config user.name "yunding-publisher"
fi
if ! git config user.email >/dev/null 2>&1; then
  git config user.email "yunding-publisher@users.noreply.github.com"
fi

# 2) 从 live 同步到发布工作树；排除敏感/大体积/本地状态
#    CHANGELOG.md 在发布树中保留累计历史，仅在缺失时从 live 播种。
if [ ! -f "$PUB_DIR/CHANGELOG.md" ] && [ -f "$ROOT/CHANGELOG.md" ]; then
  cp "$ROOT/CHANGELOG.md" "$PUB_DIR/CHANGELOG.md"
fi
python3 - "$ROOT" "$PUB_DIR" <<'PY'
import filecmp
import os
import shutil
import sys

src, dst = sys.argv[1], sys.argv[2]
TOP_EXCLUDE = {'.git', 'raw', 'state', 'logs', 'manifest.json', '.pytest_cache', '.run.lock'}
NESTED_EXCLUDE = {'__pycache__'}
REL_EXCLUDE_FILES = {'eval/slice.json', 'eval/slice_mixed.json', 'finish_recovery.sh'}
REL_EXCLUDE_DIRS = {'store/snapshots', 'store/official/raw'}
PRESERVE_TOP_FILES = {'CHANGELOG.md'}


def excluded(rel, is_dir):
    parts = rel.split('/')
    if parts[0] in TOP_EXCLUDE:
        return True
    if is_dir and any(p in NESTED_EXCLUDE for p in parts):
        return True
    if is_dir and rel in REL_EXCLUDE_DIRS:
        return True
    return False


desired = set()
for dirpath, dirnames, filenames in os.walk(src, topdown=True):
    rel_dir = os.path.relpath(dirpath, src)
    rel_dir = '' if rel_dir == '.' else rel_dir.replace(os.sep, '/')
    keep_dirs = []
    for d in dirnames:
        rel = f'{rel_dir}/{d}' if rel_dir else d
        if excluded(rel, True):
            continue
        keep_dirs.append(d)
        desired.add(rel)
    dirnames[:] = keep_dirs
    for fn in filenames:
        rel = f'{rel_dir}/{fn}' if rel_dir else fn
        if excluded(rel, False):
            continue
        if not rel_dir and fn in PRESERVE_TOP_FILES:
            continue
        if fn.endswith('.pyc'):
            continue
        desired.add(rel)
        sp = os.path.join(src, rel)
        dp = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(dp), exist_ok=True)
        if not os.path.exists(dp) or not filecmp.cmp(sp, dp, shallow=False):
            shutil.copy2(sp, dp)

# 删除发布树中多余文件/目录，保留 .git 与 CHANGELOG.md
for dirpath, dirnames, filenames in os.walk(dst, topdown=True):
    rel_dir = os.path.relpath(dirpath, dst)
    rel_dir = '' if rel_dir == '.' else rel_dir.replace(os.sep, '/')
    if not rel_dir:
        dirnames[:] = [d for d in dirnames if d != '.git']
    keep_dirs = []
    for d in dirnames:
        rel = f'{rel_dir}/{d}' if rel_dir else d
        if rel not in desired:
            shutil.rmtree(os.path.join(dirpath, d))
            continue
        keep_dirs.append(d)
    dirnames[:] = keep_dirs
    for fn in filenames:
        rel = f'{rel_dir}/{fn}' if rel_dir else fn
        if not rel_dir and fn in PRESERVE_TOP_FILES:
            continue
        if rel not in desired:
            os.remove(os.path.join(dirpath, fn))
PY

# 3) 有无变更
if [ -z "$(git status --porcelain)" ]; then
  echo "NO_DIFF: 没有可提交的变更，跳过"
  exit 0
fi

HEAD_SHORT="$(git rev-parse --short HEAD)"
MANIFEST_INFO="$(python3 - "$ROOT/manifest.json" <<'PY'
import hashlib
import json
import os
import sys

p = sys.argv[1]
if not os.path.exists(p):
    print('manifest n/a')
    raise SystemExit(0)
try:
    data = open(p, 'rb').read()
    m = json.loads(data.decode('utf-8'))
    files = m.get('files') if isinstance(m, dict) else m
    n = len(files) if hasattr(files, '__len__') else 0
    print(f'manifest {n} 文件 {hashlib.sha256(data).hexdigest()[:12]}')
except Exception:
    print('manifest n/a')
PY
)"
LINE="- ${TODAY} | ${NOTE} | ${MANIFEST_INFO} | commit ${HEAD_SHORT}"

# 4) dry-run：只打印将提交文件与变更摘要
if [ "$DRY_RUN" = "1" ]; then
  git add -A
  echo "=== 将提交的文件 ==="
  git status --short
  echo "=== 变更摘要 ==="
  git diff --cached --stat
  echo "=== 将追加的 CHANGELOG 行 ==="
  echo "$LINE"
  echo "=== DRY_RUN：未 commit、未 push ==="
  git reset --quiet
  exit 0
fi

# 5) 追加 CHANGELOG 并做敏感词扫描
TOKEN_NEEDED="$TOKEN_FILE"
[ -f "$TOKEN_NEEDED" ] || { echo "PUSH_FAIL: 缺少 $TOKEN_NEEDED" >&2; exit 1; }
TOKEN_MODE="$(stat -c '%a' "$TOKEN_NEEDED")"
if [ "$TOKEN_MODE" != "600" ] && [ "$TOKEN_MODE" != "400" ]; then
  echo "PUSH_FAIL: $TOKEN_NEEDED 权限为 $TOKEN_MODE，应为 600" >&2
  exit 1
fi

CHANGELOG_BAK="$(mktemp)"
cp CHANGELOG.md "$CHANGELOG_BAK"
python3 - "$PUB_DIR/CHANGELOG.md" "$LINE" <<'PY'
import os
import sys

p, line = sys.argv[1], sys.argv[2]
if os.path.exists(p):
    s = open(p, encoding='utf-8').read()
else:
    s = '# 更新日志\n'
if s and not s.endswith('\n'):
    s += '\n'
s += line + '\n'
open(p, 'w', encoding='utf-8').write(s)
PY

if ! python3 - "$PUB_DIR" <<'PY'
import os
import sys

root = sys.argv[1]
patterns = ["RGAPI" + "-", "ghp" + "_", "github" + "_pat_", "AK" + "IA", "BEGIN PRIVATE " + "KEY", "/trae" + "/shared"]
hits = []
for dirpath, dirnames, filenames in os.walk(root, topdown=True):
    dirnames[:] = [d for d in dirnames if d != '.git' and d != '__pycache__']
    for fn in filenames:
        p = os.path.join(dirpath, fn)
        try:
            data = open(p, 'rb').read()
        except Exception:
            continue
        text = data.decode('utf-8', 'ignore')
        for i, pat in enumerate(patterns, 1):
            if pat in text:
                hits.append((os.path.relpath(p, root), i))
if hits:
    for rel, idx in hits:
        print(f'secret_scan_hit: pattern#{idx} file={rel}')
    sys.exit(1)
print('secret_scan_ok')
PY
then
  cp "$CHANGELOG_BAK" CHANGELOG.md
  rm -f "$CHANGELOG_BAK"
  echo "SECRET_SCAN_FAIL: 命中敏感词，拒绝提交与推送" >&2
  exit 1
fi
rm -f "$CHANGELOG_BAK"

# 6) commit（普通提交）+ 普通 push（不 force）
git add -A
if git diff --cached --quiet; then
  echo "NO_DIFF: 暂存区无变更，跳过"
  exit 0
fi
git commit --quiet -m "publish: ${NOTE} (${TODAY})"
NEW_COMMIT="$(git rev-parse --short HEAD)"

# 通过临时 GIT_ASKPASS 提供 token：不打印、不写入 remote URL
ASKPASS="$(mktemp)"
trap 'rm -f "$ASKPASS"' EXIT
cat > "$ASKPASS" <<'ASK'
#!/bin/sh
case "$1" in
  *sername*) printf '%s\n' "x-access-token" ;;
  *) cat "$GH_TOKEN_FILE" ;;
esac
ASK
chmod 700 "$ASKPASS"

if ! GH_TOKEN_FILE="$TOKEN_FILE" GIT_ASKPASS="$ASKPASS" GIT_TERMINAL_PROMPT=0 \
     git push --quiet origin main; then
  echo "PUSH_FAIL: git push origin main 失败（本地提交 $NEW_COMMIT）" >&2
  exit 1
fi
rm -f "$ASKPASS"
trap - EXIT

# 同步更新本地 live 的 CHANGELOG，保持源与公开仓库历史一致
if [ -f "$ROOT/CHANGELOG.md" ]; then
  python3 - "$ROOT/CHANGELOG.md" "$LINE" <<'PY'
import os
import sys

p, line = sys.argv[1], sys.argv[2]
s = open(p, encoding='utf-8').read()
if line not in s.splitlines():
    if s and not s.endswith('\n'):
        s += '\n'
    s += line + '\n'
    open(p, 'w', encoding='utf-8').write(s)
PY
fi

echo "PUSH_OK $NEW_COMMIT $NOTE"
