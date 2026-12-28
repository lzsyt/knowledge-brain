"""在独立 QA 库中以合成 Codex 日志验证夜间索引、真实 MCP 和会话提示。"""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import tempfile
from unittest.mock import patch

from kb import automatic, chat_index, chat_log, chat_search, database, event, evidence
from kb.api import Brain
from tests.acceptance import MCP
from tests.recovery import guard


def message(at, role, text, **fields):
    """生成受支持的可见发言，不使用本机真实记录。"""
    kind = "input_text" if role == "user" else "output_text"
    return {"timestamp": at.isoformat(), "type": "response_item",
            "payload": dict(type="message", role=role, content=[{"type": kind, "text": text}], **fields)}


def write_source(base, name, root, records, *, source="cli"):
    """模拟不同主会话、子会话和不同时间的文件。"""
    header = {"type": "session_meta", "payload": {"id": name, "cwd": str(root), "source": source}}
    path = base / (name + ".jsonl")
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [header, *records]))
    stamp = datetime.fromisoformat(records[-1]["timestamp"]).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def verify(home):
    """从公开版服务读回完整证据，最终确认关闭索引后旧引用失效。"""
    checks = {}
    project = "chat-" + secrets.token_hex(5)
    root, other = home / "root", home / "root" / "nested"
    other.mkdir(parents=True)
    base = home / "sessions"
    base.mkdir()
    brain = Brain(project, root)
    stranger = Brain(project + "-other", other)
    midnight = datetime.now(chat_index.ZONE).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=2)
    before = midnight - timedelta(minutes=1)
    morning = midnight + timedelta(hours=2, minutes=30)
    question = "蓝莓订单为什么要分箱发货？"
    answer = "冷链包裹限重，所以蓝莓订单需要分箱发货。"
    records = [message(before, "user", question), message(before, "assistant", answer, phase="final_answer")]
    path = write_source(base, "demo-a", root, records)
    with patch("kb.chat_log.files", side_effect=AssertionError("默认不扫描")):
        chat_index.nightly(morning)
    checks["opt_in"] = not chat_index.settings(brain, "status")["enabled"]
    chat_index.settings(brain, "enable")
    checks["idempotent_enable"] = chat_index.settings(brain, "enable")["enabled"]
    write_source(base, "foreign", other, records)
    write_source(base, "child", root, records, source={"subagent": {}})
    write_source(base, "cross", root, [message(before, "user", "越过午夜的问答"),
                                     message(midnight, "assistant", "次日补录")])
    write_source(base, "old", root, [message(before-timedelta(days=7), "user", question),
                                    message(before-timedelta(days=7), "assistant", answer)])
    wrong = ["工单号为 5678", "订单号是 CD456", "工单 #123、#125", "订单 AB123456.2"]
    for index, number in enumerate(wrong):
        write_source(base, f"code-{index}", root, [message(before, "user", number + " 的处理结果"),
                                                  message(before, "assistant", "已处理完成")])
    checks["outside_window"] = chat_index.nightly(midnight) is None
    with patch.object(chat_log, "turns", side_effect=evidence.FileChangedError):
        checks["busy_file"] = chat_index.nightly(morning)["failed_roots"] == 1
    checks["retryable"] = chat_index.settings(brain, "status")["through_at"] is None
    checks["new_only"] = chat_index.nightly(morning)["messages"] == 2 + 2 * len(wrong)
    checks["repeat"] = chat_index.nightly(morning)["messages"] == 0
    checks["next_window"] = chat_index.nightly(morning + timedelta(days=1))["messages"] == 2
    with database.connect() as db:
        rows = db.execute("SELECT * FROM chat_message WHERE root=%s", (str(root),)).fetchall()
        checks["no_raw"] = all(x not in str(rows) for x in (question, answer, "demo-a", ".jsonl"))
        checks["no_promote"] = not db.execute(
            "SELECT 1 FROM memory_revision WHERE project=%s", (project,)).fetchone()
        db.execute("INSERT INTO auto_binding(root,client,target) VALUES (%s,'codex','wsl')", (str(root),))
    with MCP(project, root) as client, MCP(stranger.project, other) as foreign:
        client.rpc("initialize", {})
        foreign.rpc("initialize", {})
        tools = client.rpc("tools/list", {})["result"]["tools"]
        checks["readonly"] = ({"chat_search", "chat_read"} <= {t["name"] for t in tools}
                              and all(t["annotations"]["readOnlyHint"] for t in tools))
        hits = client.call("chat_search", query="蓝莓订单", role="user")["hits"]
        checks["project"] = len(hits) == 1 and hits[0]["snippet"] == question
        ref = hits[0]["reference"]
        checks["source"] = client.call("chat_read", reference=ref)["text"] == question
        checks["paged"] = client.call("chat_read", reference=ref, offset=2, limit=2)["text"] == "订单"
        checks["time"] = len(client.call("chat_search", query="", chat_from=midnight.isoformat())["hits"]) == 1
        checks["time_bound"] = not client.call("chat_search", query="蓝莓", chat_to=before.isoformat())["hits"]
        checks["bad_time"] = client.denied("chat_search", query="蓝莓", chat_from="2026-01-02")
        checks["other_project"] = (not foreign.call("chat_search", query="蓝莓")["hits"]
                                   and foreign.call("chat_read", reference=ref)["status"] == "UNAVAILABLE")
        checks["no_path"] = client.denied("chat_read", reference=str(path))
        checks["not_normal_search"] = not client.call("search", query="蓝莓订单")["hits"]
        checks["no_mixed_codes"] = all(not client.call("chat_search", query=n + " 的处理结果")["hits"]
                                      for n in ("工单号为 1234", "订单号是 AB123",
                                                "工单 #123、#124", "订单 AB123456.1"))
        checks["exact_codes"] = all(client.call("chat_search", query=n)["hits"] for n in wrong)
        checks["masked_number"] = not client.call("chat_search", query="订单号是 123456789012")["hits"]

        def submit(sid, text):
            """模拟已接入的 Codex 用户事件，经过公开服务真实套接字。"""
            payload = dict(hook_event_name="UserPromptSubmit", session_id=sid, cwd=str(root), prompt=text)
            return json.dumps(event.forward("codex", "wsl", payload), ensure_ascii=False)

        prompt = "上次讨论过蓝莓订单分箱发货吗？"
        reply = submit("demo-b", prompt)
        checks["only_reference"] = reply.count("chat:") == 1 and question not in reply and answer not in reply
        checks["short_topic"] = bool(chat_search.hint(brain, "还记得蓝莓吗？", "new"))
        checks["exclude_current"] = "chat:" not in submit("demo-a", prompt)
        checks["no_recall"] = "chat:" not in submit("demo-c", "不要查聊天记录。" + prompt)
        checks["no_false_intent"] = "chat:" not in submit("demo-c", "你记得给蓝莓订单分箱发货。")
        checks["ordinary"] = "chat:" not in submit("demo-c", "蓝莓订单为什么分箱发货？")
        checks["wrong_ids"] = all(chat_search.hint(brain, "还记得" + n + "的处理结果吗", "new") is None
                                  for n in ("工单号为 1234", "工单 #123、#124", "订单 AB123456.1"))
        automatic.archive(brain, False)
        checks["pause"] = client.call("chat_read", reference=ref)["status"] == "UNAVAILABLE"
        checks["paused_scan"] = chat_index.nightly(morning + timedelta(days=2))["messages"] == 0
        previous = chat_index.settings(brain, "status")["since_at"]
        automatic.archive(brain, True)
        checks["new_boundary"] = chat_index.settings(brain, "status")["since_at"] > previous
        checks["resumed"] = client.call("chat_read", reference=ref)["text"] == question
        path.write_text(path.read_text().replace(answer, "新的回答"))
        checks["pair_changed"] = client.call("chat_read", reference=ref)["status"] == "UNAVAILABLE"
        path.unlink()
        checks["removed"] = client.call("chat_read", reference=ref)["status"] == "UNAVAILABLE"
        checks["revoked"] = chat_index.settings(brain, "disable")["messages"] == 0
        checks["disabled"] = not client.call("chat_search", query="工单")["hits"]
    chat_index.settings(brain, "enable")
    root.rename(home / "moved")
    checks["disconnected"] = not chat_index.settings(brain, "disable")["enabled"]
    with database.connect() as db:
        db.execute("DELETE FROM auto_binding WHERE root=%s", (str(root),))
    return checks


if __name__ == "__main__":
    guard()
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CODEX_HOME=tmp):
        report = verify(Path(tmp))
    print(json.dumps(report, ensure_ascii=False))
    if not all(report.values()):
        raise SystemExit("未通过：" + str([k for k, v in report.items() if not v]))
