"""在隔离测试库和一次性客户端目录验收新对话、项目管理及跨端召回。"""

import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from unittest.mock import patch

from kb import automatic, client, conversation, database, event, portable, summarize
from kb.api import Brain
from tests.recovery import guard


def verify(home):
    """通过产品入口送入合成事件。生成结果固定，以便在未安装可选模型时也能检验事务。"""
    project = "auto-" + secrets.token_hex(4)
    root, second = home/"workspace", home/"other"
    nested = root/"nested"
    for path in (root, second, nested):
        path.mkdir()
    primary = Brain(project,root)
    other = Brain(project + "-other",nested)
    Brain(project,second)
    checks = {}
    key = ("codex","wsl")
    command = str(Path.cwd()/"full")

    def send(brain, msg, number, *, response=False, source="codex", directory=None):
        """从模拟宿主执行同一个命令，输入与输出经过真实本地套接字。"""
        payload = {"session_id":project, "cwd":str(directory or brain.root)}
        if number is not None:
            payload["turn_id"] = str(number)
        if response:
            payload.update(hook_event_name="Stop", last_assistant_message=msg)
        else:
            payload.update(hook_event_name="UserPromptSubmit", prompt=msg)
        result = subprocess.run([command,"event",source,"wsl"], input=json.dumps(payload), text=True,
                                capture_output=True, check=True, timeout=6, cwd=brain.root)
        return json.loads(result.stdout)

    def counts():
        """一次查询覆盖多个根、多项目，忽略其他回归预置的工程。"""
        return {r["project"]: r for r in automatic.projects()["projects"]}

    def queued(brain):
        """包含未配对输入，用于核实隐私、停用清理和不交叉归档。"""
        with brain.db() as db:
            return db.execute("SELECT count(*) AS n FROM auto_turn WHERE project=%s",
                              (brain.project,)).fetchone()["n"]

    def manage(brain, action, **options):
        """从真实管理命令验证目录失效后仍可撤销，不能依靠打开旧的 Brain 对象通过测试。"""
        result = subprocess.run([command, "auto", "--project", brain.project, "--root", str(brain.root)],
                                env=dict(os.environ, WSL_DISTRO_NAME=""),
                                input=json.dumps(dict(action=action, **options)), text=True,
                                capture_output=True, timeout=10)
        return json.loads(result.stdout) if result.returncode == 0 else None

    prompt = "我们决定订单通知使用消息队列，避免外部服务变慢影响支付。"
    question = "之前为什么订单通知使用消息队列？"
    answer = "已记下。订单通知异步投递，支付保持同步。合成引文标记"
    note = {"title":"订单通知使用消息队列","body":prompt,"kind":"decision","quote":prompt + "\n" + answer}
    send(primary,prompt,1)
    checks["off_by_default"] = not queued(primary) and not counts()[project]["connected"]
    if Path.home() != home:
        raise RuntimeError("请使用隔离客户端目录")
    for name in ("codex","dsh","claude"):
        automatic.settings(primary,name,"wsl","enable")
    send(other,prompt,2)
    send(primary,prompt,2,directory=second)
    checks["only_enabled_roots"] = not queued(primary) and not queued(other)
    automatic.settings(other,*key,"enable")
    for text in ("不要归档这次讨论", "token=only-synthetic-test", "请不要记录本次讨论",
                 "请勿收集本轮对话。", "这次聊天不要存档。", "Please do not archive this conversation.",
                 "Don’t save this. We decided on Redis."):
        send(primary,text,3)
        send(primary,answer,3,response=True)
    send(primary,prompt,4)
    send(primary,"password=only-synthetic-test",4,response=True)
    checks["filter_both_sides"] = not queued(primary)
    # 快速连续提问，后一个回答先到，前一个回复重复。最终摘要应按提问先后排列。
    send(primary,"订单通知要如何避免阻塞支付？",5)
    send(primary,prompt,6)
    send(primary,answer,6,response=True)
    send(primary,answer,5,response=True)
    send(primary,answer,5,response=True)
    with patch.object(summarize,"generate",return_value=[note]) as model:
        conversation.process(0)
        turns = model.call_args.args[0]
        checks["two_turns"] = len(turns)==2 and turns[1]["user"]==prompt and not queued(primary)
    rid = primary.pending()["items"][0]["id"]
    data = automatic.command(primary,{"action":"read","id":rid})
    checks["review_only_proof"] = ("合成引文标记" in data["quote"] and
                                    "合成引文标记" not in json.dumps(primary.read(rid),ensure_ascii=False))
    export = home/"export.jsonl"
    portable.export_file(primary,export)
    checks["no_quotes_in_export"] = "合成引文标记" not in export.read_text()
    checks["candidate_hidden"] = not send(primary,question,7,source="claude")
    send(primary,"",7,source="claude",response=True)
    info = counts()[project]
    checks["roots_count_once"] = (info["total"]==info["pending"]==1 and len(info["roots"])==2
                                   and counts()[other.project]["total"]==0)
    automatic.command(primary,{"action":"confirm","id":rid,"reason":"核对合成原文"})
    for name in ("dsh","claude"):
        reply = send(primary,question,8,source=name)
        context = reply.get("hookSpecificOutput",{}).get("additionalContext","")
        checks["recall_"+name] = prompt in context and "合成引文标记" not in context
        send(primary,"",8,source=name,response=True)
    checks["foreign_excluded"] = not send(other,question,9)
    send(other,"",9,response=True)
    # 子仓即使物理上在父项目中，也须先登记。工作树的 .git 可能是文件。
    repo = root / "unregistered"
    repo.mkdir()
    (repo / ".git").touch()
    checks["nested_git_blocked"] = (not send(primary,question,90,directory=repo)
                                    and not queued(primary))
    checks["multiline"] = bool(send(primary,question + "\n支付是否同步？",91))
    send(primary,"",91,response=True)
    # 一处关闭对整个项目生效，包括正在处理的批次。另一项目保留独立设置。
    send(primary,prompt,10)
    send(primary,answer,10,response=True)

    def pause_during_generation(_):
        """模拟用户在模型推理期间停用。旧结果不得在关闭后重新写回。"""
        automatic.archive(primary,False)
        return [note]

    with patch.object(summarize,"generate",side_effect=pause_during_generation):
        conversation.process(0)
    hint = send(primary,question,11)
    send(primary,answer,11,response=True)
    send(other,prompt,12)
    send(other,answer,12,response=True)
    projects = counts()
    checks["independent_switch"] = (not projects[project]["enabled"] and projects[other.project]["enabled"]
                                    and not queued(primary) and queued(other)==1 and bool(hint)
                                    and projects[project]["total"]==1 and not projects[project]["pending"])
    legacy = dict(project=project,root=str(root),cwd=str(root),prompt="我们决定使用旧钩子提交的候选。")
    checks["legacy_paused"] = client.request("learn",legacy)["stored"] == 0 and not primary.pending()["items"]
    with patch.object(summarize,"generate",side_effect=TimeoutError):
        try:
            conversation.process(0)
        except TimeoutError:
            pass
    checks["failure_visible"] = automatic.settings(other,*key,"status")["failed"]==1
    automatic.archive(other,False)
    automatic.archive(primary,True)
    send(primary,"暂定取消支付重试。",13)
    send(primary,answer,13,response=True)
    reject = dict(note,title="候选取消重试",body="考虑取消支付重试。",kind="proposal")
    with patch.object(summarize,"generate",return_value=[reject]):
        conversation.process(0)
        rejected = primary.pending()["items"][0]["id"]
        automatic.command(primary,{"action":"reject","id":rejected,"reason":"尚未讨论完毕"})
        send(primary,"暂定取消支付重试。",13)
        send(primary,answer,13,response=True)
        conversation.process(0)
    checks["rejected_not_recreated"] = (not primary.pending()["items"] and counts()[project]["total"]==1
                                         and primary.read(rejected)["status"]=="rejected")

    # 同一个无轮号的会话跨项目交错使用，两侧的输入应当独立。另一侧暂停时也不能误删。
    send(primary,prompt,None)
    send(other,question,None)
    checks["paused_no_turn"] = queued(primary)==1 and not queued(other)
    automatic.archive(other,True)
    send(other,question,None)
    send(primary,answer,None,response=True)
    send(other,answer,None,response=True)
    checks["separate_no_turn"] = all(automatic.settings(b,*key,"status")["queued"]==1
                                     for b in (primary,other))
    automatic.archive(other,False)
    # 同一批产出两个待审项，分开确认和拒绝。重放同一批次不会复活拒绝项。
    # 标题中的“不”与下一行的“记录”不得被拼接成拒绝意图，导致整个批次始终回滚。
    first = dict(note,title="我们决定订单记录不删除。",body="用户原话　我们决定订单记录不删除。\n助手回复　保留历史。")
    second_note = dict(note,title="合成选择乙",body="决定通知投递使用独立线程。")
    with patch.object(summarize,"generate",return_value=[first,second_note]):
        conversation.process(0)
        a,b = primary.pending()["items"]
        automatic.command(primary,{"action":"confirm","id":a["id"],"reason":"合成测试确认甲"})
        automatic.command(primary,{"action":"reject","id":b["id"],"reason":"合成测试拒绝乙"})
        send(primary,prompt,None)
        send(primary,answer,None,response=True)
        conversation.process(0)
    checks["independent_notes"] = (primary.read(a["id"])["status"]=="confirmed"
                                   and primary.read(b["id"])["status"]=="rejected"
                                   and not primary.pending()["items"] and not queued(primary))
    automatic.settings(primary,*key,"disable")
    checks["shared_hook_retained"] = automatic.settings(other,*key,"status")["installed"]
    automatic.settings(other,*key,"disable")
    for name in ("dsh","claude"):
        automatic.settings(primary,name,"wsl","disable")
    checks["last_detaches"] = not automatic.settings(primary,*key,"status")["installed"]
    checks["legacy_only_pause"] = (manage(primary,"archive",enabled=False) is not None
                                   and client.request("learn",legacy)["stored"]==0)
    checks["legacy_only_resume"] = (manage(primary,"archive",enabled=True) is not None
                                    and client.request("learn",legacy)["stored"]==1
                                    and not counts()[project]["connected"])
    # 唯一根被移走时拒绝开启，停止操作只根据原登记，不应写入另一个项目。
    lost = home / "lost"
    lost.mkdir()
    moved = Brain(project+"-moved",lost)
    options = dict(client="codex",target="wsl")
    checks["windows_wrong_root"] = manage(moved,"enable",client="codex",target="windows") is None
    automatic.settings(moved,*key,"enable")
    send(moved,prompt,92)
    lost.rename(home / "renamed")
    checks["lost_can_pause"] = (bool(manage(moved,"status",**options)["unavailable"])
                                and manage(moved,"archive",enabled=False) is not None
                                and not queued(moved)
                                and manage(moved,"archive",enabled=True) is None)
    checks["lost_can_disconnect"] = (not manage(moved,"disable",**options)["enabled"]
                                     and not counts()[moved.project]["connected"]
                                     and manage(moved,"enable",**options) is None)
    checks["windows_mapping"] = event.linux_directory(r"D:\中文 工作区\api","windows")=="/mnt/d/中文 工作区/api"
    return {"ok":all(checks.values()),"checks":checks}


if __name__ == "__main__":
    guard()
    with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,HOME=directory):
        report = verify(Path(directory))
        print(json.dumps(report))
        raise SystemExit(0 if report["ok"] else 1)
