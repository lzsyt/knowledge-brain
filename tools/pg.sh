#!/usr/bin/env bash
# 仅运行我们独占目录中的 PostgreSQL，退出时由 systemd 转发正常停机信号。
source "$(dirname "$0")/env.sh"
dir="$VF_STATE/pg16"
[[ ! -L "$dir" ]] || exit 70
if [[ ! -f "$dir/PG_VERSION" ]]; then
    initdb -D "$dir" --no-instructions --encoding=UTF8 --locale=C.UTF-8 --auth-local=peer --auth-host=reject
fi
[[ "$(cat "$dir/PG_VERSION")" = 16 ]] || exit 70
exec postgres -D "$dir" -k "$PGHOST" -p "$PGPORT" -c listen_addresses= \
  -c unix_socket_permissions=0700 -c jit=off -c max_connections=42 -c shared_buffers=256MB \
  -c work_mem=8MB -c maintenance_work_mem=64MB -c max_parallel_workers_per_gather=2 \
  -c log_statement=none -c log_min_error_statement=panic -c statement_timeout=45000 \
  -c idle_in_transaction_session_timeout=300000
