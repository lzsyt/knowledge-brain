"""主实例后台任务。检查已保存的文件引用，仅在夜间处理用户单独启用的会话索引。"""
from datetime import date, datetime, timezone
import json
from pathlib import Path
import subprocess
import threading

from . import database, evidence

_LOCK = threading.Lock()
_STATE = {"proof_scan": "pending", "backup": "pending"}


def _record(**kwargs):
    """状态只记录计数、时间和归类，不记录查询或具体文件路径。"""
    with _LOCK:
        _STATE.update(kwargs)


def snapshot():
    """健康检查只读上次扫描结果，无需重复计算摘要。"""
    if database.PROFILE == "qa":
        return {"scheduled": False}
    with _LOCK:
        return dict(_STATE, scheduled=True)


def scan(project=None):
    """按小批量复核在用引用。与用户审阅分开保存，读请求始终独立验证最新文件。"""
    count = after = 0
    mismatches = 0
    while True:
        with database.connect() as conn:
            roots = database.roots(conn)
            rows = conn.execute("""
                SELECT id,project,evidence FROM memory_revision
                WHERE id>%s AND state IN ('candidate','confirmed') AND evidence->>'type'='file'
                  AND (%s::text IS NULL OR project=%s)
                ORDER BY id LIMIT 100
            """, (after,project,project)).fetchall()
            for row in rows:
                proof = row["evidence"]
                root = proof.get("root")
                status = "unavailable"
                if root in roots.get(row["project"], ()):
                    status = evidence.verify(Path(root), proof, roots=roots)["status"]
                conn.execute("""
                    INSERT INTO proof_check(revision_id,result) VALUES (%s,%s)
                    ON CONFLICT (revision_id) DO UPDATE SET result=excluded.result, checked_at=now()
                """, (row["id"],status))
                count += 1
                if status != "match":
                    mismatches += 1
                after = row["id"]
            if len(rows) < 100:
                break
    with database.connect() as conn:
        # 归档时无法确认文件归属的引用没有安全的读取位置。只统计，不猜路径、不跨项目读取。
        unlocated = conn.execute("""
            SELECT count(*) AS n FROM memory_revision
            WHERE state IN ('candidate','confirmed') AND evidence->>'type'='codex'
              AND evidence->>'source_mode'='GIT_SOURCE'
              AND coalesce(evidence->>'state','') NOT IN ('retired','rejected','superseded')
              AND (%s::text IS NULL OR project=%s)
        """, (project, project)).fetchone()["n"]
        # 独立安装只核验已登记的文件。缺乏其他归档依据时把每条未匹配的引用计入问题。
        report = dict(checked=count, non_match=mismatches, total_sources=count + unlocated,
                      unlocated=unlocated, file_issues=mismatches, issues=mismatches + unlocated)
    report["at"] = datetime.now(timezone.utc).isoformat()
    return report


def backup():
    """有知识后每天产生一份已解码校验的本地归档。进程重启会再次核实当日快照。"""
    with database.connect() as conn:
        if not conn.execute("SELECT 1 FROM memory_revision LIMIT 1").fetchone():
            return {"state":"empty"}
    result = subprocess.run(["/bin/bash", "tools/backup.sh"], timeout=600,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    saved = json.loads(result.stdout)
    if not saved["verified"]:
        raise ValueError("备份校验失败")
    return {"state":"verified", "bytes":saved["size"], "day":str(date.today())}


def run(stop):
    """每五分钟复核，备份和扫描独立重试，错误不影响读服务。"""
    if database.PROFILE != "main":
        return
    from .chat_index import nightly
    saved = None
    while not stop.is_set():
        try:
            result = nightly(datetime.now(timezone.utc))
            if result and (result["messages"] or result["failed_roots"]):
                _record(chat_index=result)
        except Exception:
            _record(chat_index="error")
        try:
            _record(proof_scan=scan())
        except Exception:
            _record(proof_scan="error")
        if not stop.is_set() and saved != date.today():
            try:
                result = backup()
                _record(backup=result)
                if result["state"] == "verified":
                    saved = date.today()
            except Exception:
                _record(backup={"state":"error"})
        stop.wait(300)
