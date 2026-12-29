#!/usr/bin/env bash
# =============================================================================
# 把本地已构建的 AlphaAgents-CN 镜像打标签并推送到镜像仓库。
#
# 用法：
#   docker login ghcr.io                      # 先登录（只需一次）
#   scripts/docker-push.sh -r ghcr.io/your-name -t 0.7.7
#   scripts/docker-push.sh -r registry.cn-hangzhou.aliyuncs.com/your-ns -t 0.7.7 -l
#
# 参数：
#   -r  镜像仓库前缀（必填）
#   -t  版本标签（必填，避免误覆盖已发布版本）
#   -n  镜像名（默认 alphaagents-cn）
#   -l  同时更新 latest
#   -s  跳过登录提示
#   -h  查看帮助
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REGISTRY=""
TAG=""
IMAGE_NAME="alphaagents-cn"
ALSO_LATEST=0
SKIP_LOGIN=0

usage() { sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; }

while getopts "r:t:n:lsh" opt; do
  case "$opt" in
    r) REGISTRY="$OPTARG" ;;
    t) TAG="$OPTARG" ;;
    n) IMAGE_NAME="$OPTARG" ;;
    l) ALSO_LATEST=1 ;;
    s) SKIP_LOGIN=1 ;;
    h) usage; exit 0 ;;
    *) usage; exit 1 ;;
  esac
done

if [ -z "$REGISTRY" ]; then
  echo "错误：必须用 -r 指定镜像仓库前缀，例如 ghcr.io/your-name" >&2
  exit 1
fi

step() { printf '\033[36m==> %s\033[0m\n' "$1"; }

if [ -z "$TAG" ]; then
  echo "错误：推送时必须用 -t 显式指定版本标签。" >&2
  exit 1
fi
PROJECT_VERSION="$(grep -m1 -E '^version[[:space:]]*=' pyproject.toml | sed -E 's/.*"([^"]+)".*/\1/' || true)"
TAG_BASE="${TAG%%-*}"
if [ "$TAG_BASE" != "$PROJECT_VERSION" ]; then
  echo "错误：推送标签 $TAG 与 pyproject.toml 版本 $PROJECT_VERSION 不一致。" >&2
  exit 1
fi
if [ "$ALSO_LATEST" -eq 1 ] && [ "$TAG" != "$PROJECT_VERSION" ]; then
  echo "错误：预发布标签 $TAG 不得更新 latest。" >&2
  exit 1
fi
RELEASE_TAG="refs/tags/v${TAG}"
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

LOCAL_IMAGE="${IMAGE_NAME}:${TAG}"
REMOTE_IMAGE="${REGISTRY%/}/${IMAGE_NAME}"

if ! docker image inspect "$LOCAL_IMAGE" >/dev/null 2>&1; then
  echo "错误：本地不存在镜像 $LOCAL_IMAGE。请先执行：scripts/docker-build.sh -t $TAG" >&2
  exit 1
fi
IMAGE_VERSION="$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.version" }}' "$LOCAL_IMAGE" 2>/dev/null)" || {
  echo "错误：无法读取本地镜像版本元数据，拒绝推送。" >&2
  exit 1
}
if [ "$IMAGE_VERSION" != "$TAG" ]; then
  echo "错误：镜像元数据版本 $IMAGE_VERSION 与推送标签 $TAG 不一致。" >&2
  exit 1
fi

if [ "$SKIP_LOGIN" -eq 0 ]; then
  echo "提示：若尚未登录，请先执行  docker login ${REGISTRY%%/*}"
fi

step "打标签 ${LOCAL_IMAGE} -> ${REMOTE_IMAGE}:${TAG}"
docker tag "$LOCAL_IMAGE" "${REMOTE_IMAGE}:${TAG}"

step "推送 ${REMOTE_IMAGE}:${TAG}"
docker push "${REMOTE_IMAGE}:${TAG}"

if [ "$ALSO_LATEST" -eq 1 ]; then
  step "更新 latest"
  docker tag "$LOCAL_IMAGE" "${REMOTE_IMAGE}:latest"
  docker push "${REMOTE_IMAGE}:latest"
fi

echo
echo "推送完成：${REMOTE_IMAGE}:${TAG}"
[ "$ALSO_LATEST" -eq 1 ] && echo "            ${REMOTE_IMAGE}:latest"
