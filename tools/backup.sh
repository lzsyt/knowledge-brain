#!/usr/bin/env bash
# 每个 profile 在独立目录发布快照。只连接运行中的专用实例，不随备份启动服务。
source "$(dirname "$0")/env.sh"
exec python -I - <<'PY'
from datetime import date
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

import psycopg


profile = os.environ["VFULL_PROFILE"]
database = "kb_full_" + profile
state = Path(os.environ["VF_STATE"])
dumps = state / "dumps"
host = Path(os.environ["PGHOST"])
data = state / "pg16"
keep = int(os.environ.get("VFULL_BACKUP_KEEP", "7"))
snapshot = os.environ.get("VFULL_QA_SNAPSHOT", "")
pattern = re.compile(rf"vfull-{database}-(\d{{4}}-\d{{2}}-\d{{2}})-([a-f0-9]{{64}})\.dump")


def verify_instance():
    """校验本机专属 Unix 套接字及真实数据目录，避免错误实例产生貌似成功的归档。"""
    socket = host / ".s.PGSQL.56541"
    if (profile not in {"qa", "main"} or database != os.environ["PGDATABASE"]
            or host.resolve() != Path.cwd() / "run" / profile
            or data.resolve() != Path.cwd() / "local" / profile / "pg16"
            or not socket.is_socket() or socket.is_symlink() or socket.stat().st_uid != os.getuid()
            or (data / "PG_VERSION").read_text().strip() != "16"):
        raise RuntimeError("拒绝非本实例备份")
    with psycopg.connect("", connect_timeout=5) as conn:
        identity = conn.execute("""
            SELECT current_database(), current_setting('data_directory'),
                   current_setting('listen_addresses'), inet_server_addr() IS NULL
        """).fetchone()
        if identity != (database, str(data), "", True):
            raise RuntimeError("数据库实例不匹配")


def checksum(path):
    """流式计算 SHA256，避免把整份备份载入内存。"""
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def owned(path):
    """不碰同名链接、非私有文件或其他用户的文件。"""
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_uid == os.getuid() and info.st_nlink == 1)


def rotate(saved, today):
    """保留本次和最近的其余日期。只有同库文件名、权限、内容摘要均符合才会删除。"""
    archives = []
    for path in dumps.iterdir():
        match = pattern.fullmatch(path.name)
        if path == saved or not match or not owned(path):
            continue
        try:
            day = date.fromisoformat(match[1])
        except ValueError:
            continue
        archives.append((day, path.stat().st_mtime_ns, path, match[2]))
    days = {today}
    removed = 0
    for day, _, path, expected in sorted(archives, reverse=True):
        if day not in days and len(days) < keep:
            days.add(day)
        elif checksum(path) == expected:
            path.unlink()
            removed += 1
    return removed


def save(directory_fd):
    """先完整解码并落盘，文件名携带摘要，单次原子重命名发布后才允许轮换。"""
    verify_instance()
    args = ["pg_dump", "-w", "-Fc", "--dbname", database]
    if snapshot:
        # 恢复演练需要让源表签名与导出使用同一个只读快照。
        if profile != "qa" or not re.fullmatch(r"[0-9A-Fa-f]+-[0-9A-Fa-f]+-\d+", snapshot):
            raise ValueError("只允许 QA 快照")
        args.append("--snapshot=" + snapshot)
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=dumps) as tmp:
        staged = Path(tmp) / "data.dump"
        subprocess.run([*args, "-f", staged], check=True)
        if not owned(staged):
            raise RuntimeError("备份权限异常")
        subprocess.run(["pg_restore", "--exit-on-error", "--file=/dev/null", staged], check=True)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        sha = checksum(staged)
        today = date.today()
        dest = dumps / f"vfull-{database}-{today}-{sha}.dump"
        if os.path.lexists(dest) and (not owned(dest) or checksum(dest) != sha):
            raise RuntimeError("拒绝覆盖异常归档")
        os.replace(staged, dest)
        os.fsync(directory_fd)
    removed = rotate(dest, today)
    os.fsync(directory_fd)
    print(json.dumps(dict(database=database, path=str(dest), sha256=sha, size=dest.stat().st_size,
                          retention=keep, removed=removed, verified=True)))


if not 1 <= keep <= 365:
    raise ValueError("VFULL_BACKUP_KEEP 必须为 1 到 365")
fd = os.open(dumps, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
try:
    # 同实例并发触发时只允许一份导出，避免轮换与另一个导出争抢。
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    save(fd)
finally:
    os.close(fd)
PY
