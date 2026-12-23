#!/usr/bin/env bash
# 临时用户单元在 WSL 会话内常驻，不写 systemd 全局配置，禁止 IP 套接字。
source "$(dirname "$0")/env.sh"
exec 9>"$VF_RUN/lifecycle.lock"
flock -w 90 9
run_unit() {
    local name=$1
    shift
    systemd-run --quiet --user --collect --unit="$unit-$name" --working-directory="$VF_DIR" \
      -p UMask=0077 -p NoNewPrivileges=yes -p RestrictAddressFamilies=AF_UNIX -p TasksMax=128 \
      -p "StandardOutput=append:$VF_STATE/$name.log" -p "StandardError=append:$VF_STATE/$name.log" \
      --setenv="VFULL_PROFILE=$VFULL_PROFILE" --setenv="KB_ENCODER=$KB_ENCODER" \
      --setenv="KB_FUSION=${KB_FUSION:-llamaindex}" --setenv="KB_RERANKER=$KB_RERANKER" --setenv="HOME=$VF_STATE" "$@"
}
if [[ "$1" == stop ]]; then
    for name in api pg; do
        if systemctl --user is-active --quiet "$unit-$name"; then systemctl --user stop "$unit-$name"; fi
    done
    exit
fi
if ! systemctl --user is-active --quiet "$unit-pg"; then
    run_unit pg -p KillSignal=SIGINT -p KillMode=mixed -p TimeoutStopSec=60s /bin/bash "$VF_DIR/tools/pg.sh"
fi
for i in {1..150}; do
    if pg_isready -q -d postgres -t 1; then break; fi
    sleep 0.2
done
[[ $(psql -XAt -d postgres -c 'SHOW data_directory') == "$VF_STATE/pg16" ]]
[[ -z "$(psql -XAt -d postgres -c 'SHOW listen_addresses')" ]]
if [[ $(psql -XAt -d postgres -c "SELECT 1 FROM pg_database WHERE datname='$PGDATABASE'") != 1 ]]; then
    createdb "$PGDATABASE"
fi
PGOPTIONS="-c client_min_messages=warning" psql -Xq -v ON_ERROR_STOP=1 -f sql/schema.sql
if [[ "$1" == pg ]]; then exit; fi
if ! systemctl --user is-active --quiet "$unit-api"; then
    run_unit api -p "After=$unit-pg.service" -p "Requires=$unit-pg.service" \
      -p Restart=on-failure -p RestartSec=5 /bin/bash "$VF_DIR/tools/service.sh"
fi
for i in {1..150}; do
    if [[ -S "$VF_RUN/brain.sock" ]] && python -m kb.client; then exit; fi
    sleep 0.25
done
echo "常驻进程未就绪，检查 $VF_STATE/api.log" >&2
exit 1
