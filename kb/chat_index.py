"""逐目录显式启用 Codex 夜间索引。日常自动归档和人工审核继续独立工作。"""

import argparse
from datetime import timedelta, timezone
import json
import os
from pathlib import Path
import sys

from . import automatic, chat_log, chat_search, database, evidence, hook, scope
from .api import Brain


ZONE = timezone(timedelta(hours=8))


def settings(brain, action):
    """只允许本地控制台改变授权。禁用时立即移除该根的线索和时间边界，不动原始文件。"""
    root = str(brain.root)
    with automatic._management_db(brain, write=action != "status") as db:
        current = db.execute("SELECT * FROM chat_source WHERE root=%s", (root,)).fetchone()
        if action == "disable":
            db.execute("DELETE FROM chat_source WHERE root=%s", (root,))
            db.execute("DELETE FROM chat_message WHERE root=%s", (root,))
        elif action == "enable":
            home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            base = scope._absolute(home / "sessions")
            if not base.is_dir() or base.stat().st_uid != os.getuid():
                raise ValueError("请先核对当前用户的 Codex 会话目录")
            if current and current["sessions_dir"] != str(base):
                raise ValueError("请先停用原有目录")
            if not current:
                db.execute("INSERT INTO chat_source(root,sessions_dir) VALUES (%s,%s)", (root, str(base)))
        elif action != "status":
            raise ValueError("未知操作")
        return db.execute("""
            SELECT s.root IS NOT NULL AS enabled, p.archive_enabled,
                   s.since_at, s.through_at,
                   (SELECT count(*) FROM chat_message WHERE root=r.root) AS messages
            FROM project_root r JOIN kb_project p USING(project)
            LEFT JOIN chat_source s USING(root) WHERE r.root=%s
        """, (root,)).fetchone()


def _index_root(db, root, cutoff):
    """同一根的新增记录和进度一起提交。跨午夜问答以最终答复为准，暂停前后的问答不拼接。"""
    source = db.execute("""
        SELECT s.*,r.project FROM chat_source s JOIN project_root r USING(root)
          JOIN kb_project p USING(project)
         WHERE root=%s AND p.archive_enabled AND s.since_at<%s
           AND (s.through_at IS NULL OR s.through_at<%s)
         FOR UPDATE OF s SKIP LOCKED
    """, (root, cutoff, cutoff)).fetchone()
    if not source:
        return 0
    target = source["project"], root
    roots = database.roots(db)
    if hook.automatic_binding(roots, root) != target:
        return 0
    since = max(source["since_at"], source["through_at"] or source["since_at"])
    base = Path(source["sessions_dir"])
    added = 0
    for key, name in chat_log.files(base):
        try:
            # 只读完整、归属明确的主会话。文件在读取中被改写时，丢弃该文件的整个批次。
            batch = []
            for session, question, answer in chat_log.turns(base, name, roots, target, since=since, cutoff=cutoff):
                if question[1] < source["since_at"]:
                    continue
                digest = chat_log.digest(root, key, session, question, answer)
                for role, (_, stamp, text) in (("user", question), ("assistant", answer)):
                    terms = chat_search.words(text)
                    if terms:
                        batch.append((root, key, session, question[0], role, stamp, digest, sorted(terms)))
        except evidence.FileChangedError:
            # 文件仍在写入时回滚本根的整个批次，保留旧进度，下次重试不会漏记或重复。
            raise
        except (ValueError, TypeError):
            # 非普通文件、链接和无效事件不构成可用证据。
            continue
        if batch:
            # 无词序、无正文、无宿主会话编号。词项只作筛选，显示前还要重新核对原文。
            with db.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO chat_message(root,file_key,session_hash,turn_pos,role,spoken_at,digest,lex)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,array_to_tsvector(%s::text[]))
                """, batch)
            added += len(batch)
    db.execute("UPDATE chat_source SET through_at=%s WHERE root=%s", (cutoff, root))
    return added


def nightly(now):
    """北京时间 02:30 至 02:59 内尝试，错过整段时间就在下个窗口补上。白天不扫描。"""
    local = now.astimezone(ZONE)
    if local.hour != 2 or local.minute < 30:
        return None
    cutoff = local.replace(hour=0, minute=0, second=0, microsecond=0)
    with database.connect() as db:
        roots = db.execute("SELECT root FROM chat_source").fetchall()
    added = errors = 0
    for row in roots:
        try:
            with database.connect() as db:
                added += _index_root(db, row["root"], cutoff)
        except (OSError, ValueError, RuntimeError, database.psycopg.Error):
            # 单个项目离线不妨碍其他项目补录。事务回滚后保留旧边界。
            errors += 1
    return {"messages": added, "failed_roots": errors, "before": cutoff.isoformat()}


def main():
    """命令行只管理本人选定的目录，无任意日志路径或跳过夜间时段的参数。"""
    parser = argparse.ArgumentParser(description="Codex 夜间索引与历史查阅", allow_abbrev=False)
    parser.add_argument("action", choices=("enable", "disable", "status", "search", "read"))
    parser.add_argument("--project", default=os.getenv("KB_PROJECT"))
    parser.add_argument("--root", type=Path, default=os.getenv("KB_ROOT"))
    args = parser.parse_args()
    if not args.root or not args.root.is_absolute() or not args.project:
        parser.error("请指定已登记的项目和绝对根目录")
    # 原项目目录被移动后，仍允许按登记原值查看和撤销，不给新路径开通读权限。
    if args.action in ("disable", "status"):
        brain = args
    else:
        brain = Brain(args.project, args.root, readonly=args.action != "enable", register=False)
    if args.action in ("search", "read"):
        fields = json.loads(sys.stdin.buffer.read(16385))
        call = chat_search.search if args.action == "search" else chat_search.read
        result = call(brain, **fields)
    else:
        result = settings(brain, args.action)
    print(json.dumps(result, default=str, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("操作未完成，请检查项目登记、会话目录和输入。")
