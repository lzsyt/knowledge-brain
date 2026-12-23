"""VFull 专用集群。始终使用当前程序目录内的私有套接字，拒绝业务连接。"""
import os
from pathlib import Path
from getpass import getuser

import psycopg
from psycopg.rows import dict_row


BASE = Path(__file__).resolve().parents[1]
PROFILE = os.getenv("VFULL_PROFILE", "main")
if PROFILE not in ("main", "qa"):
    raise ValueError("未知运行环境")
RUN = BASE / "run" / PROFILE
DB = "kb_full_" + PROFILE


def connect():
    """拒绝 libpq 中可重定向主机的变量，校验数据目录后才允许读写。"""
    if any(os.environ.get(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise ValueError("请使用独立运行入口")
    if RUN.resolve() != RUN or RUN.stat().st_uid != os.getuid() or RUN.stat().st_mode & 0o077:
        raise ValueError("实例目录不安全")
    conn = psycopg.connect("", host=str(RUN), port=56541, dbname=DB, user=getuser(),
                           row_factory=dict_row, connect_timeout=3, autocommit=True)
    try:
        row = conn.execute("SELECT inet_server_addr() IS NULL AS private, current_setting('data_directory') AS dir").fetchone()
        if not row["private"] or row["dir"] != str(BASE / "local" / PROFILE / "pg16"):
            raise ValueError("数据库不是独立 VFull 实例")
        conn.autocommit = False
        return conn
    except Exception:
        conn.close()
        raise


def roots(conn):
    """取得登记快照。目录列表只用于内部验证，不回传给模型。"""
    out = {}
    for row in conn.execute("SELECT project,root FROM project_root"):
        out.setdefault(row["project"], []).append(row["root"])
    return out


def register(conn, catalog):
    """原子增量登记。不同项目允许父子目录，精确同根不能重复归属。"""
    from .scope import binding
    conn.execute("LOCK TABLE project_root IN SHARE ROW EXCLUSIVE MODE")
    registered = roots(conn)
    for project, paths in catalog.items():
        conn.execute("INSERT INTO kb_project(project) VALUES (%s) ON CONFLICT DO NOTHING", (project,))
        for path in paths:
            if path not in registered.setdefault(project, []):
                registered[project].append(path)
            if binding(registered, path) != (project, path):
                raise ValueError("根目录归属冲突")
            conn.execute("INSERT INTO project_root(root,project) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                         (path, project))
            if conn.execute("SELECT project FROM project_root WHERE root=%s", (path,)).fetchone()["project"] != project:
                raise ValueError("根目录已归属其他项目")
    return {"projects":len(catalog), "roots":sum(map(len, catalog.values()))}
