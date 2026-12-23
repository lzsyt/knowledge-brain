#!/usr/bin/env bash
# 只有用户明确选择本机提炼时才运行。仅取固定版本的量化权重和词表，下载过程与会话隔离。
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
dest="${KB_MODELS:-models}"
if [[ -L "$dest" ]]; then exit 70; fi

# 校验旧文件可直接复用。新下载先落到同一目录的临时文件，完整性校验通过才替换。
python3 -B - <<'PY' | while read -r repo rev file hash; do
from kb.summarize import ASSETS, REPOSITORY, REVISION
for path, (_, digest) in ASSETS.items():
    print(REPOSITORY, REVISION, path, digest)
PY
    folder="$dest/${repo##*/}"
    target="$folder/${file##*/}"
    if [[ -L "$folder" || -L "$target" ]]; then exit 70; fi
    mkdir -p -- "$folder"
    if [[ -f "$target" ]] && printf '%s  %s\n' "$hash" "$target" | sha256sum -c - --status; then
        continue
    fi
    pending=$(mktemp -- "$target.part.XXXXXXXX")
    trap 'rm -f -- "$pending"' EXIT
    curl -q --proto '=https' --proto-redir '=https' --fail --location --silent --show-error \
        --retry 2 --connect-timeout 15 --max-time 1800 \
        "https://huggingface.co/$repo/resolve/$rev/$file" --output "$pending"
    printf '%s  %s\n' "$hash" "$pending" | sha256sum -c - --status
    mv -T -- "$pending" "$target"
    trap - EXIT
done
