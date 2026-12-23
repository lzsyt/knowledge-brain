"""VFULL_PROFILE=qa ./full qa tests.recovery 仅在独立 QA 实例验证新备份。"""

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

import psycopg
from psycopg import sql


ROOT = Path.cwd()
HOST = ROOT / "run/qa"
STATE = ROOT / "local/qa"
SOURCE = "kb_full_qa"
KEYS = {
    "kb_project": ("project",),
    "auto_binding": ("root", "client", "target"),
    "auto_turn": ("id",),
    "project_root": ("root",),
    "memory_revision": ("id",),
    "review_event": ("event_id",),
    "search_chunk": ("revision_id", "part"),
    "proof_check": ("revision_id",),
}


def guard():
    """校验专属启动入口、实例目录和套接字后方可建立任何连接。"""
    expected = {
        "VFULL_PROFILE": "qa", "VF_DIR": str(ROOT), "VF_STATE": str(STATE),
        "VF_RUN": str(HOST), "PGHOST": str(HOST), "PGPORT": "56541", "PGDATABASE": SOURCE,
    }
    if (any(os.environ.get(k) != v for k, v in expected.items())
            or any(os.environ.get(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"))):
        raise RuntimeError("仅允许从独立 QA 配置启动恢复演练")
    for directory in (HOST, STATE, STATE / "pg16", STATE / "dumps"):
        info = directory.lstat()
        if (directory.resolve() != directory or not stat.S_ISDIR(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.getuid()):
            raise RuntimeError("拒绝不受信的 QA 目录")
    socket = HOST / ".s.PGSQL.56541"
    if (not socket.is_socket() or socket.is_symlink() or socket.stat().st_uid != os.getuid()
            or (STATE / "pg16/PG_VERSION").read_text().strip() != "16"):
        raise RuntimeError("QA 实例未就绪")


def verify_connection(conn, database):
    """源库和副本均须在同一独占集群内，禁止 TCP 连接。"""
    actual = conn.execute("""
        SELECT current_database(), current_setting('data_directory'), current_setting('listen_addresses'),
               inet_server_addr() IS NULL, current_setting('unix_socket_directories')
    """).fetchone()
    if actual != (database, str(STATE / "pg16"), "", True, str(HOST)):
        raise RuntimeError("恢复演练的实际连接与指定 QA 实例不符")


def signatures(conn):
    """逐表流式对比有序原文，序列另核对定义、当前位置与首次取值状态。"""
    conn.execute("SET LOCAL TIME ZONE 'UTC'")
    tables = [row[0] for row in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    )]
    if not set(KEYS).issubset(tables):
        raise RuntimeError("业务表缺失")
    checks = {}
    for table in tables:
        # 分块的主键是修订与分片号两列。后续新增表也纳入校验，按行序列化结果排序。
        order = (sql.SQL(",").join(map(sql.Identifier, KEYS[table])) if table in KEYS
                 else sql.SQL('row_to_json(t)::text COLLATE "C"'))
        stmt = sql.SQL("SELECT row_to_json(t)::text FROM public.{} t ORDER BY {}").format(
            sql.Identifier(table), order
        )
        h = hashlib.sha256()
        count = 0
        with conn.cursor(name="material") as cur:
            cur.itersize = 128
            cur.execute(stmt)
            for (text,) in cur:
                h.update(text.encode() + b"\n")
                count += 1
        checks[table] = (count, h.hexdigest())
    sequences = {}
    for name, *parameters in conn.execute("""
        SELECT sequencename, start_value, min_value, max_value, increment_by, cycle, cache_size
          FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename
    """).fetchall():
        state = conn.execute(sql.SQL("SELECT last_value,is_called FROM public.{}").format(
            sql.Identifier(name)
        )).fetchone()
        sequences[name] = (parameters, state)
    if not {"memory_revision_id_seq", "review_event_event_id_seq"}.issubset(sequences):
        raise RuntimeError("业务序列缺失")
    return checks, sequences


def vectors(conn):
    """验证正交向量距离，再检查实有的非空非零向量能否正确自匹配。"""
    distance = conn.execute("SELECT '[1,0]'::vector <=> '[0,1]'::vector").fetchone()[0]
    if not math.isclose(distance, 1.0, abs_tol=1e-6):
        raise RuntimeError("基础向量运算失败")
    count, nonzero = conn.execute("""
        SELECT count(*), count(*) FILTER (WHERE (embedding <#> embedding) < 0)
          FROM search_chunk WHERE embedding IS NOT NULL
    """).fetchone()
    if count:
        result = conn.execute("""
            SELECT embedding <=> embedding FROM search_chunk
             WHERE embedding IS NOT NULL AND (embedding <#> embedding) < 0 LIMIT 1
        """).fetchone()
        if not result or not math.isclose(result[0], 0.0, abs_tol=1e-5):
            raise RuntimeError("恢复的业务向量无法自匹配")
    return {"embedded": count, "nonzero": nonzero, "orthogonal": True, "self_match": bool(count)}


@contextmanager
def disposable(conn):
    """仅在已核实的 QA 集群创建副本。清理前复核本次创建的名称、OID、属主。"""
    name = "kb_restore_" + secrets.token_hex(10)
    statement = sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name))
    conn.execute(statement)
    identify = """
        SELECT oid FROM pg_database WHERE datname=%s
        AND datdba=(SELECT oid FROM pg_roles WHERE rolname=current_user)
    """
    created = conn.execute(identify, (name,)).fetchone()
    if not created:
        raise RuntimeError("无法确认本次创建的副本")
    try:
        yield name
    finally:
        verify_connection(conn, SOURCE)
        if conn.execute(identify, (name,)).fetchone() != created:
            raise RuntimeError("副本身份变化，拒绝清理")
        conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        if conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            raise RuntimeError("副本清理不完整")


def restore(conn, backup):
    """通过同一只读文件描述符校验和恢复，杜绝恢复时重新解析已轮换的路径。"""
    path = Path(backup["path"])
    pattern = rf"vfull-{SOURCE}-\d{{4}}-\d{{2}}-\d{{2}}-([a-f0-9]{{64}})\.dump"
    match = re.fullmatch(pattern, path.name)
    if (not match or path.parent != STATE / "dumps" or backup["database"] != SOURCE
            or backup["sha256"] != match[1]):
        raise RuntimeError("备份归属不符")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_size != backup["size"]
                or hashlib.file_digest(stream, "sha256").hexdigest() != match[1]):
            raise RuntimeError("备份权限或完整性不符")
        stream.seek(0)
        with disposable(conn) as target:
            subprocess.run(["pg_restore", "-w", "-e", "--single-transaction", "-d", target],
                           stdin=stream, check=True)
            with psycopg.connect("", dbname=target) as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                verify_connection(db, target)
                return signatures(db), vectors(db)


def run():
    """备份入口直接参与演练。源库只读快照与导出共用，业务序列需在静默窗口校验。"""
    guard()
    with psycopg.connect("", dbname=SOURCE, autocommit=True, connect_timeout=5) as conn:
        verify_connection(conn, SOURCE)
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            snapshot = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
            expected = signatures(conn)
            output = subprocess.check_output(
                ["./full", "backup"], env=dict(os.environ, VFULL_QA_SNAPSHOT=snapshot)
            )
            backup = json.loads(output)
        actual, vector_report = restore(conn, backup)
        if actual != expected:
            raise RuntimeError("恢复表内容或序列不一致")
    tables, sequences = actual
    print(json.dumps(dict(restored=True, rows={name: data[0] for name, data in tables.items()},
                          verified_sequences=True, sequence_count=len(sequences),
                          size=backup["size"], sha256=backup["sha256"], removed_copy=True,
                          vectors=vector_report)))


if __name__ == "__main__":
    run()
