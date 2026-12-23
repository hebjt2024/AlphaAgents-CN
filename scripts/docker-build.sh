#!/usr/bin/env bash
# =============================================================================
# 构建 AlphaAgents-CN Docker 镜像（可选多架构 / 推送）
#
# 用法：
#   scripts/docker-build.sh                          # 本地单架构
#   scripts/docker-build.sh -t 0.3.1                 # 指定标签
#   scripts/docker-build.sh -p https://pypi.tuna.tsinghua.edu.cn/simple
#   scripts/docker-build.sh -t 0.7.6 -r ghcr.io/your-name -P \
#       -a linux/amd64,linux/arm64                   # 多架构并推送
#
# 参数：
#   -t  版本标签（本地构建默认读取 pyproject.toml；推送时必填）
#   -r  镜像仓库前缀（例如 ghcr.io/your-name），留空则只打本地镜像名
#   -n  镜像名（默认 alphaagents-cn）
#   -a  目标平台（默认 linux/amd64；多平台必须配合 -P）
#   -p  pip 镜像源（国内加速）
#   -m  apt 镜像源（例如 mirrors.aliyun.com）
#   -x  构建期代理（例如 http://127.0.0.1:7890）
#   -P  构建后推送
#   -N  不使用构建缓存
#   -h  查看帮助
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TAG=""
TAG_EXPLICIT=0
PROJECT_VERSION=""
REGISTRY=""
IMAGE_NAME="alphaagents-cn"
PLATFORMS=""
PIP_INDEX_URL=""
APT_MIRROR=""
PROXY=""
PUSH=0
NO_CACHE=0
BUILDER="alphaagents-builder"

usage() {
  sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'
}

while getopts "t:r:n:a:p:m:x:PNh" opt; do
  case "$opt" in
    t) TAG="$OPTARG"; TAG_EXPLICIT=1 ;;
    r) REGISTRY="$OPTARG" ;;
    n) IMAGE_NAME="$OPTARG" ;;
    a) PLATFORMS="$OPTARG" ;;
    p) PIP_INDEX_URL="$OPTARG" ;;
    m) APT_MIRROR="$OPTARG" ;;
    x) PROXY="$OPTARG" ;;
    P) PUSH=1 ;;
    N) NO_CACHE=1 ;;
    h) usage; exit 0 ;;
    *) usage; exit 1 ;;
  esac
done

step() { printf '\033[36m==> %s\033[0m\n' "$1"; }

if [ "$PUSH" -eq 1 ] && [ "$TAG_EXPLICIT" -eq 0 ]; then
  echo "错误：推送时必须显式使用 -t 指定新版本标签，避免复用 pyproject.toml 中的已发布版本。" >&2
  exit 1
fi

# ---- 版本 / 提交 / 时间 ------------------------------------------------------
PROJECT_VERSION="$(grep -m1 -E '^version[[:space:]]*=' pyproject.toml | sed -E 's/.*"([^"]+)".*/\1/' || true)"
PROJECT_VERSION="${PROJECT_VERSION:-dev}"
if [ -z "$TAG" ]; then
  TAG="$PROJECT_VERSION"
fi
TAG_BASE="${TAG%%-*}"
if [ "$TAG_BASE" != "$PROJECT_VERSION" ]; then
  echo "错误：镜像标签 $TAG 与 pyproject.toml 版本 $PROJECT_VERSION 不一致；请先同步版本号再构建。" >&2
  exit 1
fi
RELEASE_TAG="refs/tags/v${TAG}"
if [ "$PUSH" -eq 1 ]; then
  if [ -n "$(git status --porcelain --untracked-files=all)" ]; then
    echo "错误：发布前必须提交或移除全部跟踪/未跟踪改动。" >&2
    exit 1
  fi
  if ! git remote get-url origin >/dev/null 2>&1; then
    echo "错误：发布前必须配置 origin，以检查远端是否已有该版本标签。" >&2
    exit 1
  fi
  if git show-ref --verify --quiet "$RELEASE_TAG"; then
    echo "错误：本地标签 $RELEASE_TAG 已存在，拒绝重复发布。" >&2
    exit 1
  fi
  REMOTE_TAGS="$(git ls-remote --tags origin "$RELEASE_TAG" "${RELEASE_TAG}^{}")" || {
    echo "错误：无法检查 origin 上的发布标签；为避免覆盖，取消推送。" >&2
    exit 1
  }
  if [ -n "$REMOTE_TAGS" ]; then
    echo "错误：远端标签 $RELEASE_TAG 已存在，拒绝覆盖已发布版本。" >&2
    exit 1
  fi
fi
VCS_REF="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# ---- 代理（可选）------------------------------------------------------------
# 容器内的 127.0.0.1 不是宿主机：Docker Desktop 需要 host.docker.internal。
# Linux 上如果代理监听在宿主机回环地址，请显式传宿主机网关 IP。
PROXY_URL=""
if [ -n "$PROXY" ]; then
  PROXY_URL="$PROXY"
  case "$PROXY_URL" in
    *://*) ;;
    *) PROXY_URL="http://$PROXY_URL" ;;
  esac
  if printf '%s' "$PROXY_URL" | grep -Eq '^https?://(127\.0\.0\.1|localhost)(:[0-9]+)?/?$'; then
    PORT_PART="$(printf '%s' "$PROXY_URL" | sed -E 's#^https?://[^:]+:?([0-9]*)/?$#\1#')"
    [ -n "$PORT_PART" ] || PORT_PART="7890"
    PROXY_URL="http://host.docker.internal:${PORT_PART}"
    echo "提示：已把本机代理转换为容器可访问地址 $PROXY_URL"
  fi
fi

FULL_IMAGE="$IMAGE_NAME"
[ -n "$REGISTRY" ] && FULL_IMAGE="${REGISTRY%/}/$IMAGE_NAME"
PUBLISH_LATEST=0
if [ "$PUSH" -eq 0 ] || [ "$TAG" = "$PROJECT_VERSION" ]; then
  PUBLISH_LATEST=1
fi
IMAGE_TAGS="$TAG"
if [ "$PUBLISH_LATEST" -eq 1 ]; then
  IMAGE_TAGS="$IMAGE_TAGS, latest"
fi

if [ -z "$PLATFORMS" ]; then
  PLATFORMS="${DOCKER_DEFAULT_PLATFORM:-linux/amd64}"
fi
case "$PLATFORMS" in
  *,*) IS_MULTI=1 ;;
  *)   IS_MULTI=0 ;;
esac
if [ "$IS_MULTI" -eq 1 ] && [ "$PUSH" -eq 0 ]; then
  echo "错误：多架构构建（$PLATFORMS）必须配合 -P：Docker 无法把多架构镜像加载到本地。" >&2
  exit 1
fi

cat <<EOF
镜像:      $FULL_IMAGE
标签:      $IMAGE_TAGS
平台:      $PLATFORMS
版本号:    $TAG (rev=$VCS_REF, built=$BUILD_DATE)
EOF
[ -n "$APT_MIRROR" ] && echo "apt 镜像:  $APT_MIRROR"
[ -n "$PIP_INDEX_URL" ] && echo "pip 镜像:  $PIP_INDEX_URL"
[ -n "$PROXY_URL" ] && echo "构建代理:  $PROXY_URL"
echo

# ---- 准备 buildx builder（多架构与推送需要 docker-container 驱动）----------
if ! docker buildx ls --format '{{.Name}}' 2>/dev/null | grep -qx "$BUILDER"; then
  step "创建 buildx builder: $BUILDER"
  docker buildx create --name "$BUILDER" --driver docker-container >/dev/null
fi
docker buildx inspect --builder "$BUILDER" --bootstrap >/dev/null

# ---- 组装构建参数 -----------------------------------------------------------
BUILD_ARGS=(
  buildx build
  --builder "$BUILDER"
  --platform "$PLATFORMS"
  --tag "${FULL_IMAGE}:${TAG}"
  --build-arg "APP_VERSION=$TAG"
  --build-arg "VCS_REF=$VCS_REF"
  --build-arg "BUILD_DATE=$BUILD_DATE"
)
[ "$PUBLISH_LATEST" -eq 1 ] && BUILD_ARGS+=(--tag "${FULL_IMAGE}:latest")
[ -n "$PIP_INDEX_URL" ] && BUILD_ARGS+=(--build-arg "PIP_INDEX_URL=$PIP_INDEX_URL")
[ -n "$APT_MIRROR" ] && BUILD_ARGS+=(--build-arg "APT_MIRROR=$APT_MIRROR")
if [ -n "$PROXY_URL" ]; then
  BUILD_ARGS+=(--build-arg "HTTP_PROXY=$PROXY_URL" --build-arg "HTTPS_PROXY=$PROXY_URL")
  BUILD_ARGS+=(--build-arg "NO_PROXY=localhost,127.0.0.1,::1")
fi
[ "$NO_CACHE" -eq 1 ] && BUILD_ARGS+=(--no-cache)
if [ "$PUSH" -eq 1 ]; then
  BUILD_ARGS+=(--push)
else
  BUILD_ARGS+=(--load)
fi
BUILD_ARGS+=(.)

step "开始构建"
docker "${BUILD_ARGS[@]}"

echo
if [ "$PUSH" -eq 0 ]; then
  echo "构建完成: $FULL_IMAGE"
  echo "本地验证：docker run --rm -p 8000:8000 --env-file .env ${FULL_IMAGE}:${TAG}"
else
  if [ "$PUBLISH_LATEST" -eq 1 ]; then
    echo "已推送：${FULL_IMAGE}:${TAG} 和 ${FULL_IMAGE}:latest"
  else
    echo "已推送：${FULL_IMAGE}:${TAG}（预发布标签，不更新 latest）"
  fi
fi
