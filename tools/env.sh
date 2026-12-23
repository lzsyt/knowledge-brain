#!/usr/bin/env bash
# 所有入口固定在 VFull 私有运行目录，不继承全局数据库连接参数。
set -euo pipefail
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export VF_DIR=$PWD
[[ "$(pwd -P)" == "$PWD" ]] || exit 77
[[ $EUID != 0 && -O . && $(stat -c %a .) == 700 && "$PWD" =~ ^/[a-zA-Z0-9_./-]+$ ]] || exit 77
case "${VFULL_PROFILE:-main}" in
    main|qa) export VFULL_PROFILE="${VFULL_PROFILE:-main}" ;;
    *) echo "未知实例" >&2; exit 64 ;;
esac
unset PYTHONHOME PYTHONPATH
# 框架单独安装，共用推理环境的 NumPy。宿主 MCP 的 Python 依赖不受影响。
[[ ! -L .llamaindex ]] || exit 70
export PYTHONPATH="$VF_DIR/.llamaindex"
for var in ${!PG@}; do unset "$var"; done
export VF_RUN="$PWD/run/$VFULL_PROFILE" VF_STATE="$PWD/local/$VFULL_PROFILE"
for d in run local "$VF_RUN" "$VF_STATE" "$VF_STATE/dumps" "$VF_STATE/tmp"; do
    [[ ! -L "$d" ]] || exit 70
    mkdir -p "$d"
    [[ -O "$d" && $(stat -c %a "$d") = 700 ]] || exit 70
done
export TMPDIR="$VF_STATE/tmp" XDG_CACHE_HOME="$VF_STATE/tmp/cache"
export PGHOST="$VF_RUN" PGPORT=56541 PGUSER="$(id -un)" PGDATABASE="kb_full_$VFULL_PROFILE"
export PATH="$PWD/.venv/bin:$PWD/runtime/usr/lib/postgresql/16/bin:/usr/bin:/bin"
export LD_LIBRARY_PATH="$PWD/runtime/usr/lib/x86_64-linux-gnu"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
export LC_ALL=C.UTF-8 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
export KB_ENCODER="${KB_ENCODER:-base}" KB_RERANKER="${KB_RERANKER:-base}"
export KB_MODELS="$VF_DIR/models"
# 区分同一账户下的源码副本，停机命令只作用于当前安装目录。
installation=$(printf '%s' "$PWD" | sha256sum | cut -c 1-12)
unit="knowledge-brain-full-$installation-$VFULL_PROFILE"
if (( ${#VF_RUN} + 15 >= 108 )); then
    echo "安装路径过长，无法创建 PostgreSQL 本地套接字" >&2
    exit 64
fi
