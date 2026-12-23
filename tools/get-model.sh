#!/usr/bin/env bash
# 仅下载公开词表和 ONNX 权重，校验通过后原子替换。运行时不再联网。
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
choice=${1:-all}
dest=${KB_MODELS:-models}
case "$choice" in
    all|base|small|reranker) ;;
    *) echo '用法 bash tools/get-model.sh [all|base|small|reranker]' >&2; exit 2 ;;
esac

# URL 可能随上游变化，内容必须与固定摘要相同。禁用 curlrc，以免额外传递个人配置。
fetch() {
    local repo=$1 rev=$2 file=$3 expected=$4 target pending uri
    target="$dest/$repo/$(basename "$file")"
    mkdir -p -- "$dest/$repo"
    if [[ -f "$target" ]] && printf '%s  %s\n' "$expected" "$target" | sha256sum -c - --status; then
        return 0
    fi
    pending=$(mktemp "$target.part.XXXXXXXX")
    for uri in "https://huggingface.co/Xenova/$repo/resolve/$rev/$file" \
               "https://modelscope.cn/models/Xenova/$repo/resolve/master/$file"; do
        if curl -q --proto '=https' --proto-redir '=https' --fail --location \
                --silent --show-error --connect-timeout 12 --max-time 1200 --retry 1 \
                "$uri" --output "$pending" \
           && printf '%s  %s\n' "$expected" "$pending" | sha256sum -c - >/dev/null; then
            mv -- "$pending" "$target"
            printf '%s  %s\n' "$expected" "$target" | sha256sum -c -
            return 0
        fi
    done
    rm -f -- "$pending"
    printf '下载或校验失败，%s/%s\n' "$repo" "$file" >&2
    return 1
}

# 清单直接引用本地运行时用的常量，避免安装和推理采用不同版本。
python3 -B - "$choice" <<'PY' | while read -r repo rev vocab weights; do
import sys
from kb.model import ASSETS
for key, (repo, _, rev, vocab, weights) in ASSETS.items():
    if sys.argv[1] in ("all", key):
        print(repo, rev, vocab, weights)
PY
    fetch "$repo" "$rev" tokenizer.json "$vocab"
    fetch "$repo" "$rev" onnx/model_quantized.onnx "$weights"
done
