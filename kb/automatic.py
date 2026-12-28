"""本地接入和审核入口。修改客户端配置必须从本机显式操作，MCP 和会话事件均不能调用。"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sys

from . import connect, database, scope, summarize
from .api import Brain


def validate(client, target):
    """只允许公开支持的三种客户端及两类宿主环境。"""
    if client not in ("codex", "claude", "dsh") or target not in ("wsl", "windows"):
        raise ValueError("请选择 Codex、Claude Code 或 DSH，以及 Windows 或 WSL。")


def projects():
    """仅本机管理界面列出登记。按项目分别聚合根和知识，防止多目录重复计数。"""
    with database.connect() as db:
        rows = db.execute("""
            WITH directories AS (
                SELECT project, array_agg(root ORDER BY root) AS roots,
                       bool_or(EXISTS(SELECT 1 FROM auto_binding b WHERE b.root=r.root)) AS connected
                  FROM project_root r GROUP BY project
            ), totals AS (
                SELECT project,count(*) AS total,count(*) FILTER (WHERE state='candidate') AS pending,
                       count(*) FILTER (WHERE state='archived') AS archived
                  FROM memory_revision WHERE state IN ('confirmed','candidate','archived') GROUP BY project
            )
            SELECT project,d.roots,d.connected,p.archive_enabled AS enabled,p.archive_mode AS mode,
                   coalesce(t.archived,0) AS archived,
                   coalesce(t.total,0) AS total,coalesce(t.pending,0) AS pending
              FROM kb_project p JOIN directories d USING(project) LEFT JOIN totals t USING(project)
             ORDER BY project
        """).fetchall()
    return {"projects": rows, "example_root": str(Path(__file__).resolve().parents[1] / "examples")}


@contextmanager
def _management_db(target, *, write):
    """管理操作按登记原值核对项目和目录，允许失效目录停用，绝不借用上级项目或新路径。"""
    project, root = target.project, str(target.root)
    if write and getattr(target, "readonly", False):
        raise ValueError("只读会话")
    if not isinstance(project, str) or not root.startswith("/"):
        raise ValueError("请提供已登记的项目标识和绝对目录。")
    with database.connect() as db:
        if not write:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.execute("SET LOCAL search_path = pg_catalog, public")
        if write:
            # 与事件入口同序锁定登记表及项目行，停用与清队列在同一事务内完成。
            db.execute("LOCK TABLE project_root IN SHARE MODE")
        query = """
            SELECT 1 FROM kb_project p JOIN project_root r USING(project)
             WHERE p.project=%s AND r.root=%s
        """
        if not db.execute(query + (" FOR UPDATE OF p" if write else ""), (project, root)).fetchone():
            raise ValueError("项目与目录未绑定，请刷新项目列表。")
        yield db


def _unavailable(roots, project, root, target):
    """只允许从 Windows 盘符映射的路径接入原生助手。状态检查返回原因以供用户安全撤销。"""
    if target == "windows" and not re.match(r"^/mnt/[a-z](?:/|$)", root):
        return "Windows 原生助手需要 /mnt/c/... 等盘符路径。Linux 目录请选 WSL。"
    if scope.binding(roots, root) != (project, root):
        return "目录不存在或归属已变化。可关闭自动归档或撤销接入，恢复前无法启用。"
    return ""


def archive(brain, enabled):
    """项目暂停不卸载共享入口。清空未提炼的轮次，不修改历史记录、审核状态和召回。"""
    if type(enabled) is not bool:
        raise ValueError("请明确开启或关闭自动归档。")
    with _management_db(brain, write=True) as db:
        if enabled:
            bindings = db.execute("""
                SELECT root,target FROM auto_binding JOIN project_root USING(root) WHERE project=%s
            """, (brain.project,)).fetchall()
            roots = database.roots(db)
            reason = _unavailable(roots, brain.project, str(brain.root), None)
            if reason:
                raise ValueError(reason)
            if bindings and all(_unavailable(roots, brain.project, row["root"], row["target"])
                                for row in bindings):
                raise ValueError("项目没有可用的接入目录，请先核对助手及其运行位置。")
        # 旧版 KB_LEARN 可能单独存在。项目开关只控制已有入口，恢复时不替用户安装新入口。
        if enabled:
            # 只在真正恢复时抬高新问答的时间下限，避免补采暂停期间的聊天。
            db.execute("""
                UPDATE chat_source s SET since_at=clock_timestamp()
                  FROM project_root r JOIN kb_project p USING(project)
                 WHERE s.root=r.root AND p.project=%s AND NOT p.archive_enabled
            """, (brain.project,))
        db.execute("UPDATE kb_project SET archive_enabled=%s WHERE project=%s", (enabled,brain.project))
        if not enabled:
            db.execute("DELETE FROM auto_turn WHERE project=%s", (brain.project,))
    return projects()


def set_mode(brain, mode):
    """只改变本项目对话的审核方式，不启动采集，也不追认之前的候选或排队消息。"""
    if mode not in ("smart", "manual"):
        raise ValueError("审核方式应为 smart 或 manual")
    with _management_db(brain, write=True) as db:
        db.execute("UPDATE kb_project SET archive_mode=%s WHERE project=%s", (mode, brain.project))
        if mode == "manual":
            # 正在推理的批次也应遵守用户收紧的权限，不能通过快速切回智能模式绕过。
            db.execute("UPDATE auto_turn SET smart=false WHERE project=%s AND smart", (brain.project,))
    return projects()


def settings(brain, client, target, action):
    """一个客户端可服务多个根。最后一处停用时才撤销入口，不影响其他项目。"""
    validate(client, target)
    root = str(brain.root)
    key = root, client, target
    removal_failed = False
    with _management_db(brain, write=action != "status") as db:
        if action != "status":
            # 串行处理不同项目共享的同一助手配置，最后一个接入项才能撤销入口。
            db.execute("LOCK TABLE auto_binding IN SHARE ROW EXCLUSIVE MODE")
        unavailable = _unavailable(database.roots(db), brain.project, root, target)
        if action == "enable" and unavailable:
            raise ValueError(unavailable)
        enabled = bool(db.execute("""
            SELECT 1 FROM auto_binding WHERE root=%s AND client=%s AND target=%s
        """, key).fetchone())
        if action == "enable":
            if not enabled:
                db.execute("INSERT INTO auto_binding(root,client,target) VALUES (%s,%s,%s)", key)
            connect.configure(client, target, True)
            installed = enabled = True
        elif action == "disable":
            db.execute("DELETE FROM auto_binding WHERE root=%s AND client=%s AND target=%s", key)
            db.execute("DELETE FROM auto_turn WHERE root=%s AND client=%s AND target=%s", key)
            enabled = False
            other = db.execute("SELECT 1 FROM auto_binding WHERE client=%s AND target=%s", (client,target))
            if not other.fetchone():
                try:
                    connect.configure(client, target, False)
                    installed = False
                except (OSError, ValueError, RecursionError):
                    # 即使客户端文件已被手动改动，也必须先停止采集并清空队列。
                    removal_failed = True
                    installed = connect.installed(client, target)
            else:
                installed = connect.installed(client, target)
        else:
            installed = connect.installed(client, target)
        stats = db.execute("""
            SELECT count(*) FILTER (WHERE attempts=0) AS queued,
                   count(*) FILTER (WHERE attempts>0) AS failed,
                   (SELECT archive_enabled FROM kb_project WHERE project=%s) AS archive_enabled,
                   (SELECT archive_mode FROM kb_project WHERE project=%s) AS mode,
                   (SELECT count(*) FROM memory_revision WHERE project=%s AND state='candidate') AS pending
              FROM auto_turn WHERE root=%s AND client=%s AND target=%s AND answer IS NOT NULL
        """, (brain.project, brain.project, brain.project, *key)).fetchone()
    ready = summarize.available()
    message = "已关闭，现有候选和归档知识保留。"
    if removal_failed:
        message = "项目已停止采集。客户端入口无法安全移除，请手动核对并清理知识大脑配置。"
    if enabled:
        message = "已接入，请重启客户端，按提示审核并信任入口。"
        if not installed:
            message = "入口缺失或已变更，请检查客户端配置后重新启用。"
        elif not stats["archive_enabled"]:
            message = "项目采集已暂停，仍可召回已归档和已确认知识。"
        elif not ready:
            message = "本地模型未就绪，采集的对话将在本机排队，请下载模型。"
        elif stats["failed"]:
            message = "有对话提炼失败，将自动重试。请检查本地模型和可用内存。"
    if unavailable and not removal_failed:
        message = ("已关闭。" if action == "disable" else "") + unavailable
    return dict(enabled=enabled, installed=installed, model_ready=ready, unavailable=unavailable,
                message=message, **stats)


def command(brain, args):
    """按当前项目管理智能归档和人工审核。只有本地详情展示对话原文。"""
    action = args["action"]
    if action == "mode":
        return set_mode(brain, args["mode"])
    if action == "archive":
        return archive(brain, args["enabled"])
    if action in ("enable", "disable", "status"):
        return settings(brain, args["client"], args["target"], action)
    if action in ("pending", "archived"):
        return brain.pending(args.get("after", 0), archived=action == "archived")
    if action == "read":
        with brain.db() as db:
            row = brain._one(db, args["id"])
            proof = row["evidence"]
            source = proof.get("origin", proof["type"])
            if source == "automatic":
                source = f'{proof["client"]} · {proof["target"]} · {proof["turns"]} 轮 · {proof["time"]}'
                if proof.get("smart"):
                    source = "智能归档 · " + source
            elif proof.get("path"):
                source += " · " + proof["path"]
            return dict(id=row["id"], title=row["title"], body=row["body"], kind=row["kind"],
                        automatic=bool(proof.get("smart")),
                        status=brain._detail(db, row)["status"], source=source, quote=proof.get("quote", ""))
    if action in ("confirm", "reject", "retire"):
        reviewed = brain.review(args["id"], action, args["reason"],
                                expected_state="archived" if action == "retire" else "candidate")
        # 审核动作已保存不一定代表冲突消失。让桌面端明确提示仍不能召回的情况。
        return {"ok": True, "conflict": reviewed["status"] == "conflict"}
    raise ValueError("未知自动记忆操作。")


def main():
    """只绑定已有项目，不因拼写错误建立空项目。配置内容和对话不出现在异常输出中。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=os.getenv("KB_PROJECT"))
    parser.add_argument("--root", default=os.getenv("KB_ROOT"))
    args = parser.parse_args()
    data = json.loads(sys.stdin.buffer.read(65537))
    if data["action"] == "projects":
        result = projects()
    else:
        # 仅查看接入状态、撤销、暂停归档可用旧登记路径。开启和知识读写仍须通过 Brain 的真实目录校验。
        manage = (data["action"] in ("status", "disable") or
                  (data["action"] == "archive" and data.get("enabled") is False))
        target = args if manage else Brain(args.project, args.root, register=False)
        result = command(target, data)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        message = "操作失败，请检查服务、项目登记、客户端配置和复核状态。"
        if type(exc) == ValueError and str(exc) and len(str(exc)) <= 180:
            message = str(exc)
        print(json.dumps({"error": type(exc).__name__, "message": message}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
