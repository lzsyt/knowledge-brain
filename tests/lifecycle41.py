"""在独立 QA 实例验证来源修订、人工纠正和多类别检索。"""
from hashlib import sha256
import json
from pathlib import Path
import secrets
import tempfile

from kb import client, hook, portable
from kb.api import Brain
from tests.recovery import guard


def exchange(brain, path, state, title="回执投递约定"):
    """同一外部来源的后续撤回只改变状态，保持原始身份、正文与定位。"""
    body = "回执投递约定采用离线批量重发，等待九十秒。"
    source = dict(type="import", project=brain.project, id=101, version=2, state=state,
                  created_at="2001-05-01T00:00:00+00:00", proof={"type": "manual"},
                  sha256=sha256(body.encode()).hexdigest())
    source["ref"] = portable._ref(source)
    data = portable._line(dict(topic="receipt", title=title, body=body, kind="lesson", source=source))
    header = dict(project=brain.project, format=portable.FORMAT, count=1, sha256=sha256(data).hexdigest())
    path.write_bytes(portable._line(header) + data)
    return portable.import_file(brain, path)


def refused(fn, *args, **kwargs):
    """只将预期的参数拒绝算作拦截，不能把服务或模型故障算作通过。"""
    try:
        fn(*args, **kwargs)
    except ValueError:
        return True
    return False


def lifecycle(root):
    """验证同一修订经复核、失效、历史追踪和重复导入后的可见范围。"""
    name = "lifecycle-" + secrets.token_hex(5)
    brain = Brain(name, root)
    checks = {}
    path = root / "incoming.jsonl"
    question = "之前回执投递约定的离线批量重发要等待多久？"

    def search(**options):
        """读取端使用常驻服务，验证独立写入后无需重启或重建索引。"""
        return client.request("search", dict(project=name, root=str(root),
                              arguments=dict(query=question, **options)))

    incoming = exchange(brain, path, "confirmed")
    item = brain.pending()["items"][0]
    rid = item["id"]
    checks["no_auto_approval"] = incoming["imported"] == 1 and item["status"] == "candidate"
    brain.review(rid, "confirm", "核对接收方记录")
    first = search()
    checks["auto_single"] = (first["rank_reason"] == "single_or_empty" and first["mode"] == "hybrid"
                             and first["hits"][0]["status"] == "confirmed")
    checks["force_rerank"] = search(mode="rerank")["mode"] == "rerank"
    checks["identity_guard"] = refused(exchange, brain, path, "superseded", "不同标题")
    checks["refresh"] = exchange(brain, path, "superseded")["updated"] == 1
    checks["repeat"] = exchange(brain, path, "superseded")["skipped"] == 1
    checks["no_revival"] = exchange(brain, path, "confirmed")["skipped"] == 1
    old = brain.read(rid)
    checks["trace"] = (old["state"] == "confirmed" and old["status"] == "superseded"
                       and old["evidence"]["state"] == "superseded"
                       and [r["decision"] for r in old["reviews"]] == ["confirm", "source_update"]
                       and brain.audit()["issues"][0]["id"] == rid)
    checks["hidden"] = all(not search(mode=mode)["hits"]
                           for mode in ("keyword", "vector", "hybrid", "rerank", "auto"))
    history = search(include_history=True)["hits"]
    checks["history"] = len(history) == 1 and history[0]["status"] == "superseded"
    checks["warning"] = "已被替代" in str(hook._context(brain.recall(question), name))
    checks["current"] = not brain.recall(question.replace("之前", "现在"))

    # 失效来源仍可追溯，但不能作为另一个同主题现行版本的冲突依据。
    rule = root / "receipt.ini"
    rule.write_text("delay=30\n")
    fresh = brain.remember("receipt", "回执投递约定", "回执投递等待三十秒。", path=rule.name)
    newer = brain.review(fresh["id"], "confirm", "核对策略")
    checks["no_false_conflict"] = newer["status"] == "confirmed"
    rule.write_text("delay=60\n")
    checks["changed"] = brain.read(newer["id"])["status"] == "changed"
    fix = brain.remember("receipt", "回执投递约定", "回执投递等待六十秒。", path=rule.name)
    brain.review(fix["id"], "confirm", "调整等待时长", replaces=newer["id"])
    log = brain.history("receipt")
    checks["correction"] = ([row["status"] for row in log] == ["confirmed", "superseded", "superseded"]
                            and log[0]["reviews"][-1]["related_id"] == log[1]["id"]
                            and log[1]["reviews"][-1]["related_id"] == log[0]["id"])
    brain.review(fix["id"], "retire", "已弃用离线回执")
    checks["retire"] = brain.read(fix["id"])["status"] == "retired" and not search()["hits"]
    checks["bad_args"] = all(refused(brain.search, question, **opts) for opts in (
        {"include_history": "false"}, {"include_history": 1}, {"category": "other"}, {"mode": "bad"}))
    return checks


def boundaries(folder):
    """分别验证不同撤回状态和跨项目同名材料，确保分类在排序前生效。"""
    checks = {}
    path = folder / "source.jsonl"
    for state in ("retired", "superseded", "rejected"):
        root = folder / state
        root.mkdir()
        brain = Brain("inactive-" + secrets.token_hex(5), root)
        exchange(brain, path, state)
        row = brain.pending()["items"][0]
        checks[state] = (row["status"] == state
                         and refused(brain.review, row["id"], "confirm", "不能复用失效来源")
                         and not brain.search("回执投递约定")["hits"])
        hints = brain.recall("之前回执投递约定的离线批量重发要等待多久？")
        checks[state + "_recall"] = (not hints if state == "rejected" else hints[0]["status"] == state)

    root = folder / "mixed"
    root.mkdir()
    mixed = Brain("mixed-" + secrets.token_hex(5), root)
    query = "回执投递约定"
    for kind in ("workflow", "document", "lesson"):
        mixed.remember(kind, query, query + "采用消息队列", kind=kind)
    checks["foreign"] = refused(mixed.read, row["id"])
    for mode in ("keyword", "vector", "hybrid", "rerank", "auto"):
        checks["category_" + mode] = all(
            [r["kind"] for r in mixed.search(query, mode=mode, category=key, limit=1)["hits"]] == [value]
            for key, value in (("workflow", "workflow"), ("document", "document"), ("candidate", "lesson")))
    return checks


if __name__ == "__main__":
    guard()
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        own = folder / "local"
        own.mkdir()
        checks = {**lifecycle(own), **boundaries(folder)}
        print(json.dumps({"ok": all(checks.values()), "checks": checks}))
        raise SystemExit(0 if all(checks.values()) else 1)
