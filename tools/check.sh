#!/usr/bin/env bash
# 仅使用独立 QA 实例。每次回归保留新的原始报告，避免重复运行覆盖首测结论。
export VFULL_PROFILE=qa KB_ENCODER=base KB_RERANKER=base
unset KB_PROJECT KB_ROOT KB_HOOK KB_LEARN KB_CATALOG VFULL_QA_SNAPSHOT
source "$(dirname "$0")/env.sh"
parent="$VF_STATE"
if [[ $# -gt 0 ]]; then parent="$1"; fi
[[ "$parent" = /* && -d "$parent" && -O "$parent" && ! -L "$parent" ]] || exit 64
out=$(mktemp -d "$parent/check.XXXXXXXX")
echo "reports=$out"
exec 8>"$VF_RUN/regression.lock"
flock -n 8
if ! systemctl --user is-active --quiet "$unit-pg"; then
    trap 'bash tools/launch.sh stop' EXIT
fi
bash tools/launch.sh start > "$out/health.json"
python - "$out/health.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
if not data["ready"] or data["dim"]!=768 or data["profile"]!="qa":
    raise ValueError("QA 模型未按预期启动")
if data.get("fusion") != "llamaindex" or data.get("fusion_fallback"):
    raise ValueError("QA 未实际加载 LlamaIndex 融合检索")
PY
python -m unittest discover -s tests -v >"$out/unit.log" 2>&1 || { tail -30 "$out/unit.log"; exit 1; }
tail -4 "$out/unit.log"
for suite in integration features automatic chat lifecycle41 acceptance holdout full_acceptance independent41 scale; do
    python -m "tests.$suite" > "$out/$suite.json"
    echo "$suite OK"
done
# 如本机已安装 Codex，再用临时用户目录进行离线工具协议测试。无模型回合。
if [[ -x "$HOME/.codex/packages/standalone/current/bin/codex" ]]; then
    systemd-run --user --quiet --wait --collect --pipe -p NoNewPrivileges=yes \
      -p RestrictAddressFamilies=AF_UNIX --working-directory="$VF_DIR" \
      --setenv=VFULL_PROFILE=qa /bin/bash "$VF_DIR/full" qa tests.client > "$out/client.json"
    echo "client OK"
else
    echo "client SKIP 缺少本机独立 Codex 二进制"
fi
python -m tests.recovery > "$out/recovery.json"
echo "recovery OK"
python -m kb.client > "$out/summary.json"
