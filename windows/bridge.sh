#!/usr/bin/env bash
# 桌面程序内嵌本脚本。所有可编辑字段只作位置参数，知识正文和安装压缩包只走标准输入。
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 VFULL_PROFILE=main
unset KB_CATALOG KB_PROJECT KB_ROOT KB_FUSION KB_RERANKER KB_ENCODER KB_MODELS
op=$1
dir=$2
project=$3
root=$4
if [[ "$dir" == "~/"* ]]; then dir="$HOME/${dir:2}"; fi
dir=${dir%/}
[[ "$EUID" != 0 && "$dir" =~ ^/[a-zA-Z0-9_./-]+$ && "$dir" != / && ${#dir} -le 75 ]] || exit 61
[[ $(realpath -m -- "$dir") == "$dir" ]] || exit 61

# 仅向新建目录解包。首次联网失败可重试 setup，绝不向已有安装覆盖解包。
if [[ "$op" == install ]]; then
    if [[ -e "$dir" ]]; then
        [[ -O "$dir" && -f "$dir/.desktop-4.2.0" ]] || exit 62
        cat >/dev/null
    else
        mkdir -m 700 -- "$dir" || exit 61
        tar -xzf - -C "$dir" --no-same-owner
        touch "$dir/.desktop-4.2.0"
    fi
fi
[[ -d "$dir" && -O "$dir" && $(stat -c %a "$dir") == 700 ]] || exit 61
cd -- "$dir"
[[ -f full && -x full && ! -L full && -O full && -f kb/mcp.py && -f tools/env.sh ]] || exit 63
case "$op" in
    install) exec ./full setup ;;
    start|stop|status) exec ./full "$op" ;;
    projects) exec ./full auto ;;
    summary-model) exec /bin/bash tools/get-summary-model.sh ;;
    register|init|remember|search|read|auto)
        if [[ "$root" == @example ]]; then root="$dir/examples"; fi
        # 已登记的目录移动后仍可查询状态、暂停归档并撤销接入。auto 按动作在引擎中核验目录。
        [[ "$root" == /* && ( "$op" == auto || -d "$root" ) ]] || exit 64
        if [[ "$op" == init ]]; then
            # 仅接受来源枚举和可选的预览摘要。没有摘要时只预览。
            read -r source digest
            [[ "$source" =~ ^(markdown|codex|archive)(,(markdown|codex|archive)){0,2}$ ]] || exit 65
            if [[ -n "$digest" ]]; then
                [[ "$digest" =~ ^[a-f0-9]{64}$ ]] || exit 65
                exec ./full import --project "$project" --root "$root" --source "$source" --confirm "$digest"
            fi
            exec ./full import --project "$project" --root "$root" --source "$source"
        fi
        exec ./full "$op" --project "$project" --root "$root"
        ;;
    *) exit 65 ;;
esac
