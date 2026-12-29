#!/usr/bin/env bash
# 一键发布：版本号对齐 → 提交 → 推送 main → 打 tag → 推送 tag（触发 Docker 多架构发布）。
#
# docker.yml 发布门禁要求：tag vX.Y.Z 所指提交的 pyproject.toml version 必须等于 X.Y.Z。
# 本脚本把整套发布顺序固化成一条命令；若 pyproject 已处于目标版本，自动跳过版本提升，
# 直接对当前 HEAD 打 tag。
#
# 用法：
#   bash scripts/release.sh 0.7.8            # 常规发布（展示改动后需确认）
#   bash scripts/release.sh 0.7.8 --yes      # 免确认
#   bash scripts/release.sh 0.7.8 --dry-run  # 只改文件，不做 git 操作
set -euo pipefail

VERSION="${1:-}"
YES=0
DRY_RUN=0
for arg in "${@:2}"; do
  case "$arg" in
    --yes) YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo "未知参数：$arg" >&2; exit 1 ;;
  esac
done

if [ -z "$VERSION" ]; then
  echo "用法：bash scripts/release.sh X.Y.Z [--yes|--dry-run]" >&2
  exit 1
fi
VERSION="${VERSION#v}"
if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "版本号格式应为 X.Y.Z，收到：$VERSION" >&2
  exit 1
fi
TAG="v$VERSION"

fail() { echo "错误：$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# 1. 环境校验
# ---------------------------------------------------------------------------
[ "$(git ls-remote --tags origin "refs/tags/$TAG" | wc -l)" -eq 0 ] \
  || fail "远端已存在 tag $TAG（发布过的版本不可复用），请换一个新版本号"
BRANCH="$(git branch --show-current)"
[ "$BRANCH" = "main" ] || fail "请在 main 分支执行（当前：$BRANCH）"
if [ -n "$(git status --porcelain | grep -v '^??' || true)" ]; then
  git status --porcelain | grep -v '^??' >&2
  fail "存在未提交的已跟踪改动，请先提交或暂存（未跟踪文件不影响）"
fi

CURRENT="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' pyproject.toml | head -n 1)"
[ -n "$CURRENT" ] || fail "pyproject.toml 中找不到 version 字段"

TAG_ONLY=0
if [ "$CURRENT" = "$VERSION" ]; then
  TAG_ONLY=1
  echo "== pyproject 已是 $VERSION，跳过版本提升，直接对 HEAD 打 $TAG =="
else
  higher=$(awk -v a="$VERSION" -v b="$CURRENT" 'BEGIN{
    split(a,x,"."); split(b,y,".");
    for (i=1;i<=3;i++) { if (x[i]!=y[i]) { print (x[i]>y[i]) ? 1 : 0; exit } }
    print 0 }')
  [ "$higher" = "1" ] || fail "目标版本 $VERSION 必须大于当前版本 $CURRENT（降级/重复请人工处理）"
fi

# ---------------------------------------------------------------------------
# 2. 版本号同步
# ---------------------------------------------------------------------------
CHANGED=()
replace_one() { # <文件> <旧串> <新串> <预期次数>
  local file="$1" old="$2" new="$3" expect="${4:-1}"
  [ -f "$file" ] || fail "文件不存在：$file"
  local count
  count="$(grep -oF "$old" "$file" | wc -l)"
  [ "$count" -eq "$expect" ] || fail "$file 中预期 $expect 处、实际 $count 处「$old」；请人工确认后重试"
  if [ "$count" -gt 0 ]; then
    perl -pi -e "s/\Q$old\E/$new/g" "$file"
    CHANGED+=("$file")
  fi
}
replace_all() { # <文件> <旧串> <新串>（示例文件，允许 0 处）
  local file="$1" old="$2" new="$3"
  [ -f "$file" ] || return 0
  if grep -qF "$old" "$file"; then
    perl -pi -e "s/\Q$old\E/$new/g" "$file"
    CHANGED+=("$file")
  fi
}

if [ "$TAG_ONLY" -eq 0 ]; then
  # 精确替换（各 1 处，多处即报错）
  replace_one 'pyproject.toml' "version = \"$CURRENT\"" "version = \"$VERSION\""
  # uv.lock：只改 alphaagents-cn 包块的 version，避免误伤依赖
  perl -0pi -e "s/(name = \"alphaagents-cn\"\nversion = \")\Q$CURRENT\E(\")/\${1}$VERSION\${2}/" uv.lock \
    || fail "uv.lock 替换失败"
  grep -q "name = \"alphaagents-cn\"" uv.lock || fail "uv.lock 缺少 alphaagents-cn 块"
  CHANGED+=('uv.lock')
  replace_one 'Dockerfile' "ARG APP_VERSION=$CURRENT" "ARG APP_VERSION=$VERSION"
  replace_one 'docker-compose.yml' "APP_VERSION:-$CURRENT" "APP_VERSION:-$VERSION"
  replace_one 'webui/backend/server.py' "os.getenv(\"APP_VERSION\", \"$CURRENT\")" "os.getenv(\"APP_VERSION\", \"$VERSION\")"
  replace_one '.env.example' "APP_VERSION=$CURRENT" "APP_VERSION=$VERSION"

  # 以下文件中的版本号只作示例，全局替换即可
  for f in .github/workflows/docker.yml docs/DOCKER.md \
           scripts/docker-build.sh scripts/docker-build.ps1 \
           scripts/docker-push.sh scripts/docker-push.ps1 \
           scripts/docker-deploy.sh scripts/docker-deploy.ps1; do
    replace_all "$f" "$CURRENT" "$VERSION"
  done
  # 只改“适用版本”行，避免误改历史变更记录
  if [ -f docs/FEATURES_AND_API.md ] && grep -q '^> *适用版本' docs/FEATURES_AND_API.md; then
    perl -pi -e "if (/^> ?适用版本/) { s/\Q$CURRENT\E/$VERSION/g }" docs/FEATURES_AND_API.md
    CHANGED+=('docs/FEATURES_AND_API.md')
  fi

  # 3. 自检
  AFTER="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' pyproject.toml | head -n 1)"
  [ "$AFTER" = "$VERSION" ] || fail "自检失败：pyproject 版本仍为 $AFTER"
  DOCKERFILE_ARG="$(sed -nE 's/^ARG APP_VERSION=(.+)$/\1/p' Dockerfile | head -n 1)"
  [ "$DOCKERFILE_ARG" = "$VERSION" ] || fail "自检失败：Dockerfile APP_VERSION=$DOCKERFILE_ARG"
  if command -v uv >/dev/null 2>&1; then
    uv lock --check --offline || fail "uv lock --check 未通过，uv.lock 与 pyproject 不一致"
  else
    echo "警告：未安装 uv，跳过 uv.lock 一致性检查（CI 会执行 uv sync --frozen）" >&2
  fi
fi

# ---------------------------------------------------------------------------
# 4. 确认与执行
# ---------------------------------------------------------------------------
echo
echo "版本：$CURRENT → $VERSION（tag $TAG）"
if [ "${#CHANGED[@]}" -gt 0 ]; then
  echo "将修改以下文件并提交："
  printf '  - %s\n' "${CHANGED[@]}"
else
  echo "无文件改动（tag-only 模式）"
fi
echo "随后：push main → push $TAG（触发 Docker 多架构发布）"
echo

if [ "$DRY_RUN" -eq 1 ]; then echo "DryRun：未执行任何 git 操作"; exit 0; fi
if [ "$YES" -ne 1 ]; then
  read -r -p "确认发布？(y/N) " answer
  [[ "$answer" =~ ^[yY] ]] || { echo "已取消"; exit 0; }
fi

if [ "$TAG_ONLY" -eq 0 ]; then
  git add -- "${CHANGED[@]}"
  git commit -m "chore: 提升版本至 $VERSION"
fi
git push origin main
git tag "$TAG" || fail "git tag $TAG 失败（若本地残留同名 tag，先执行 git tag -d $TAG）"
git push origin "$TAG"

echo
echo "发布已触发：https://github.com/hebjt2024/AlphaAgents-CN/actions"
echo "镜像（构建完成后）：ghcr.io/hebjt2024/alphaagents-cn:$VERSION 与 :latest"
