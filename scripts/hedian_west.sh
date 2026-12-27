#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="hedian-zephyr-build:local"
# Zephyr的native_sim仅支持Linux，macOS上通过Linux容器执行同一条west命令
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  docker run --platform linux/arm64 -e HTTP_PROXY="${HTTP_PROXY:-}" -e HTTPS_PROXY="${HTTPS_PROXY:-}" ubuntu:24.04 bash -c '
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq && apt-get install -y -qq cmake ninja-build gcc g++ make python3 python3-pip python3-venv device-tree-compiler git >/dev/null
    python3 -m pip install --break-system-packages -q west jsonschema pyelftools packaging pykwalify >/dev/null
  '
  docker commit "$(docker ps -lq)" "$IMAGE" >/dev/null
  docker rm -f "$(docker ps -lq)" >/dev/null
fi
# run子命令用于在Linux容器内执行native_sim生成的ELF可执行文件
if [ "${1:-}" = "run" ]; then
  shift
  exec docker run --rm --platform linux/arm64 -v "$ROOT:/work" -w /work "$IMAGE" "$@"
fi
exec docker run --rm --platform linux/arm64 -e ZEPHYR_TOOLCHAIN_VARIANT=host -v "$ROOT:/work" -w /work "$IMAGE" west "$@"
