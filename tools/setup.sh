#!/usr/bin/env bash
# 仅展开本地 PostgreSQL 和 Python 环境。此入口不启动实例或写入业务数据。
set -euo pipefail
source "$(dirname "$0")/env.sh"
if [[ $(uname -sm) != 'Linux x86_64' ]] ||
   ! (source /etc/os-release && [[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]]) ||
   ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
    echo 'VFull 4.2 要求 Ubuntu 24.04 x86_64 和 Python 3.12' >&2
    exit 64
fi

for dir in packages packages/wheels runtime .venv models; do
    [[ ! -L "$dir" ]] || exit 70
    mkdir -p "$dir"
    [[ -O "$dir" ]] || exit 70
done

# 仅在二进制不完整时读取系统已有 APT 元数据，不刷新系统软件源或安装系统服务。
pg="$VF_DIR/runtime/usr/lib/postgresql/16"
if [[ ! -x "$pg/bin/pg_ctl" || ! -x "$pg/bin/postgres" || ! -x "$pg/bin/psql" ||
      ! -x "$pg/bin/initdb" || ! -x "$pg/bin/pg_dump" || ! -f "$LD_LIBRARY_PATH/libpq.so.5" ||
      ! -f "$pg/lib/vector.so" || ! -f runtime/usr/share/postgresql/16/extension/vector.control ]]; then
    (
        cd packages
        shopt -s nullglob
        opts=(-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=)
        archives=()
        for package in postgresql-16 postgresql-client-16 libpq5 postgresql-16-pgvector; do
            files=("$package"_*_amd64.deb)
            if (( ${#files[@]} == 0 )); then
                apt-get "${opts[@]}" -o Acquire::Retries=1 download "$package"
                files=("$package"_*_amd64.deb)
            fi
            if (( ${#files[@]} != 1 )) || [[ ! -f "${files[0]}" || -L "${files[0]}" ]]; then
                echo "缺少唯一可校验的安装包 $package" >&2
                exit 65
            fi
            # 缓存的 deb 也要对照 APT 收录的对应版本，避免误解包其他软件。
            file="${files[0]}"
            version=$(dpkg-deb -f "$file" Version)
            digest=$(apt-cache "${opts[@]}" show "$package=$version" |
                     awk '/^SHA256:/ && !found { print $2; found=1 }')
            [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || exit 65
            printf '%s  %s\n' "$digest" "$file" | sha256sum -c -
            archives+=("$file")
        done
        for file in "${archives[@]}"; do
            dpkg-deb -x "$file" "$VF_DIR/runtime"
        done
    )
fi
"$pg/bin/postgres" --version
"$pg/bin/psql" --version

# 已安装完整时只检查锁定版本。首次联网只取 wheel，后续可直接从私有缓存恢复。
if [[ ! -x .venv/bin/python ]]; then
    /usr/bin/python3 -m venv .venv
fi
export PIP_CONFIG_FILE=/dev/null
pip_cmd=(.venv/bin/python -m pip --isolated --no-input --disable-pip-version-check --no-cache-dir)
locked=(--only-binary=:all: --no-deps -r requirements-bge.lock)
offline=(--no-index --find-links packages/wheels)
if ! "${pip_cmd[@]}" install --dry-run "${offline[@]}" "${locked[@]}" >/dev/null 2>&1; then
    "${pip_cmd[@]}" download --dest packages/wheels --index-url https://pypi.org/simple \
        --retries 2 --timeout 45 "${locked[@]}"
fi
"${pip_cmd[@]}" install "${offline[@]}" "${locked[@]}"

# 框架新增依赖独立放置，复用已锁定的 BGE 运行库，尤其不替换 NumPy。
li=(--only-binary=:all: --no-deps --require-hashes -r requirements-llamaindex.lock)
if [[ ! -d .llamaindex ]]; then
    if ! "${pip_cmd[@]}" install --dry-run "${offline[@]}" "${li[@]}" >/dev/null 2>&1; then
        "${pip_cmd[@]}" download --dest packages/wheels --index-url https://pypi.org/simple \
            --retries 2 --timeout 45 "${li[@]}"
    fi
    pending=$(mktemp -d "$VF_DIR/.li-install.XXXXXXXX")
    "${pip_cmd[@]}" install --no-compile --target "$pending" "${offline[@]}" "${li[@]}"
    mv -T "$pending" .llamaindex
fi
"${pip_cmd[@]}" check
.venv/bin/python - <<'PY'
from importlib.metadata import version
from pathlib import Path
import psycopg, numpy, onnxruntime, tokenizers
from kb import llama_fusion

# 重复安装时同时核验隔离目录，拒绝用不兼容版本继续。
for entry in Path("requirements-llamaindex.lock").read_text().splitlines():
    package, expected = entry.split()[0].split("==")
    if version(package) != expected:
        raise RuntimeError("框架依赖版本不匹配，检查 .llamaindex 目录中的 " + package)
PY
bash tools/get-model.sh all
