"""独立黑盒验收。仅用合成数据和公开接口，不读服务端实现，不写报告文件。

在隔离库的实验根目录执行 python -m tests.acceptance。
24 道基础题要求前五全中且前三至少 22 题；另计 8 道近义挑战，不混入基础成绩。
每次创建两个随机测试项目，原样保留数据库行供现场排查，只清理本次临时工作区。
"""

import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from kb.api import Brain


# 八道中文短词、八道代码标识和八道自然问题。每条资料都有同领域的干扰项。
# 检索时只给问题，不给编号、目标、分组或排序提示。
FIXTURES = (
    ("熔断策略", "远端连续错误后暂停请求一分钟，恢复时只放行一个探测包。", "熔断"),
    ("工单去重", "以工单编号和客户端编号的组合作为唯一业务标记，避免二次创建。", "去重"),
    ("导出限流", "同一租户每秒只能发出五次报表导出请求，超限延后。", "限流"),
    ("草稿加密", "编辑器的离线文件只能以密文写入本地，用户重新登录后读取。", "加密"),
    ("搜索降级", "语义模型不可用时保留精确词法匹配，并标注结果范围受限。", "降级"),
    ("归档补偿", "文档转储失败后进入专用待办，夜间按文档号重做。", "补偿"),
    ("账单拆分", "客户跨月消费应按自然月产生独立发票，各自计算舍入差额。", "拆分"),
    ("索引预热", "工作进程启动时载入热销书目的目录树，减少首次查询耗时。", "预热"),
    ("作业租约失效", "处理端遇到 JobLeaseLost 必须丢弃本轮结果，原工作由队列重新分发。", "JobLeaseLost"),
    ("收据流水", "ReceiptLedger 记录外部支付系统提供的交易号码，拒绝复用。", "ReceiptLedger"),
    ("设备同步游标", "新固件使用 sync_cursor_v2 继续上次传输，新旧游标分开存储。", "sync_cursor_v2"),
    ("网关等待头", "客户端收到 Retry-After 应按服务端给出的时间等待，再次请求。", "Retry-After"),
    ("渲染缓存", "服务端渲染片段的键名由 FragmentCacheKey 构造，必须包含语言。", "FragmentCacheKey"),
    ("数据保留窗口", "保留期由 audit_retention_days 控制，默认半年。", "audit_retention_days"),
    ("路由选择", "灰度集群收到 X-Route-Group 时按指定分组选择镜像站。", "X-Route-Group"),
    ("投递结果", "下载器记录 ChecksumMismatch 后重新拉取完整安装包。", "ChecksumMismatch"),
    ("失败订单重试", "支付订单在网络错误时最多重试三次，间隔逐次加倍。", "订单遇到网络错误可以重试几遍"),
    ("库存锁释放", "库存锁必须随数据库事务结束释放，不能等到下一次任务。", "库存锁应该什么时候释放"),
    ("图片导出格式", "用于印刷的图片导出选择无损格式，网页预览保留缩略图。", "用于印刷的图片为何导出为无损格式"),
    ("目录重建顺序", "每晚先重建作者目录索引，再更新图书详情链接。", "作者目录索引和图书详情链接先更新哪个"),
    ("离线草稿冲突", "云端和手机各有改动时生成新的草稿副本，由用户合并。", "手机和云端的草稿都有改动怎么办"),
    ("发票金额核对", "发票金额与支付流水不符时暂停发货，由财务核对。", "发票金额和支付流水对不上还发货吗"),
    ("设备时钟漂移", "设备上报时间比网关晚一分钟需记录漂移告警，保留原始时间。", "设备时间晚于网关多久要告警"),
    ("草稿保存频率", "编辑期间每十五秒保存草稿，退出前最后写一次。", "编辑期间多久保存一次草稿"),
)
# 同义挑战集独立计分。报告完整失配，不把关键词命中等同于理解了语义。
PARAPHRASES = (
    (0, "依赖方反复报异常，怎么临时阻止流量继续打过去"),
    (1, "如何防止客户重复提交同一个服务单"),
    (2, "批量下载统计表的速度上限是多少"),
    (4, "向量引擎停摆时还能按字面查东西吗"),
    (6, "一笔费用横跨两个会计期间该开几张票"),
    (11, "服务过载后哪项响应字段告诉调用方何时再试"),
    (17, "扣减商品余量占用的互斥资源何时归还"),
    (23, "写文章过程中系统隔多少时间自动存盘"),
)


class MCP:
    """真实 stdio 子进程的单请求客户端。每次请求都检查帧号和协议结果。"""

    def __init__(self, project, root):
        self.seq = 0
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "kb.mcp"],
            env=dict(os.environ, KB_PROJECT=project, KB_ROOT=str(root)),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        finally:
            self.proc.stdout.close()

    def rpc(self, method, params, notify=False):
        """顺序发送请求，超时直接中止本次验收，不忽略丢失的回执。"""
        frame = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self.seq += 1
            frame["id"] = self.seq
        self.proc.stdin.write((json.dumps(frame, ensure_ascii=False) + "\n").encode())
        self.proc.stdin.flush()
        if notify:
            return None
        if not select.select([self.proc.stdout], [], [], 60)[0]:
            raise TimeoutError(method)
        wire = self.proc.stdout.readline(2**20)
        if not wire.endswith(b"\n"):
            raise RuntimeError("MCP_FRAME_MISSING")
        result = json.loads(wire)
        if result.get("jsonrpc") != "2.0" or result.get("id") != self.seq:
            raise RuntimeError("MCP_FRAME_MISMATCH")
        return result

    def call(self, name, **arguments):
        """核实结构化内容和文本内容一致。"""
        r = self.rpc("tools/call", {"name": name, "arguments": arguments})
        data = r.get("result", {})
        if r.get("error") or data.get("isError"):
            raise RuntimeError("MCP_TOOL_FAILED_" + name)
        payload = data["structuredContent"]
        if json.loads(data["content"][0]["text"]) != payload:
            raise RuntimeError("MCP_CONTENT_MISMATCH")
        return payload

    def denied(self, name, **arguments):
        """主动请求越界数据时，必须明确拒绝，且错误帧本身也不能含目标资料。"""
        r = self.rpc("tools/call", {"name": name, "arguments": arguments})
        denied = r.get("error") or r.get("result", {}).get("isError") is True
        return bool(denied) and FOREIGN_MARK not in json.dumps(r)

    def search(self, query, **params):
        return self.call("search", query=query, limit=5, **params)["hits"]


FOREIGN_MARK = "ExclusiveBorealProof"
WHY = "合成验收记录，仅在本次实验范围内由测试者确认。"


def record(suite, name, ok):
    """硬门槛失败保留名称，后续独立检查继续运行。"""
    if name in suite["checks"]:
        raise RuntimeError("DUPLICATE_CHECK")
    suite["checks"][name] = bool(ok)


def confirmed(brain, topic, title, body, *, replaces=None, **fields):
    """所有人工决策先作为候选入库，禁止隐式确认。"""
    entry = brain.remember(topic, title, body, **fields)
    if entry["state"] != "candidate":
        raise RuntimeError("WRITE_BYPASSED_REVIEW")
    return brain.review(entry["id"], "confirm", WHY, replaces=replaces)


def scope_ok(rows, project):
    """同时检查标识与返回的整个载荷，避免检索摘要泄漏。"""
    return (
        len(rows) <= 5
        and len({row["id"] for row in rows}) == len(rows)
        and all(row["project"] == project for row in rows)
        and FOREIGN_MARK not in json.dumps(rows)
    )


def stats(samples):
    """零表示未进前五。P95 使用最近秩定义，保留原始名次供独立复核。"""
    n = len(samples)
    elapsed = sorted(sample[2] for sample in samples)
    return {
        "n": n,
        **{f"top{k}": sum(1 <= r <= k for _, r, _ in samples) for k in (1, 3, 5)},
        "mrr_at_5": round(sum(1/r for _, r, _ in samples if r) / n, 4),
        "p95_ms": round(elapsed[math.ceil(n * .95) - 1], 2),
        "ranks": {label: r for label, r, _ in samples},
    }


def ranking(report, mcp, project, records):
    """逐题核实精确修订和原文，跨项目命中无论名次一律失败。"""
    base = [(i, row[2]) for i, row in enumerate(FIXTURES)]
    pairs = [*base, *PARAPHRASES]
    samples = []
    for index, (i, question) in enumerate(pairs):
        label = ("Q" if index < 24 else "P") + f"{index + 1 if index < 24 else index - 23:02d}"
        report["phase"] = label
        start = perf_counter()
        hits = mcp.search(question, mode="hybrid")
        elapsed = (perf_counter() - start) * 1000
        record(report, label + "_scope", scope_ok(hits, project))
        expected = records[i]
        rank = next((j for j, hit in enumerate(hits, 1) if hit["id"] == expected["id"]), 0)
        samples.append((label, rank, elapsed))
        if rank:
            evidence = mcp.call("read", id=hits[rank-1]["id"])
            same = all(evidence[k] == expected[k] for k in ("id", "topic", "title", "project", "version", "body"))
            record(report, label + "_trace", same and evidence["status"] == "confirmed")
    report["metrics"] = {
        "base": stats(samples[:24]),
        "zh_short": stats(samples[:8]),
        "identifiers": stats(samples[8:16]),
        "natural": stats(samples[16:24]),
        "paraphrase": stats(samples[24:]),
    }
    record(report, "base_top3_at_least_22", report["metrics"]["base"]["top3"] >= 22)
    record(report, "base_top5_all", report["metrics"]["base"]["top5"] == 24)


def lifecycle(report, mcp, brain, root):
    """固定同一条连接，检查新写入可见、状态演化和来源文件的实时变化。"""
    report["phase"] = "discussion"
    candidates = brain.capture("我们决定从本月开始统一按批次记录收货时间，因为物流轨迹按批次核算。")
    record(report, "discussion_pending", candidates and all(
        item["state"] == "candidate" and mcp.call("read", id=item["id"])["status"] == "candidate"
        for item in candidates
    ))
    record(report, "smalltalk_skipped", not brain.capture("收到，谢谢。"))
    stale = brain.remember("notes", "便签留档建议", "建议所有便签保存三年。")
    rejected = brain.review(stale["id"], "reject", "验收用否决意见，不采纳。")
    record(report, "reject_review", rejected["state"] == "rejected")
    record(report, "reject_hidden", all(
        r["id"] != stale["id"] for r in mcp.search("便签留档")
    ))

    report["phase"] = "supersession"
    first = confirmed(brain, "transport", "旧通道协议 FerryOriginal", "旧站点使用轮询。")
    first_id = first["id"]
    active = confirmed(brain, "transport", "新通道协议 FerryCurrent", "现行站点改用长连接。", replaces=first_id)
    # 通过真实 stdio 验证历史修订的结构化对象与文本输出一致，并保持倒序。
    log = mcp.call("history", topic="transport")
    record(report, "history_object", [r["id"] for r in log["revisions"]][:2] == [active["id"], first_id])
    previous = mcp.call("read", id=first_id)
    now = mcp.call("read", id=active["id"])
    record(report, "old_superseded", previous["state"] == "superseded" and previous["status"] == "superseded")
    record(report, "old_exact", previous["body"] == first["body"] and previous["version"] == first["version"])
    record(report, "new_active", now["status"] == "confirmed" and now["version"] > previous["version"])
    record(report, "old_hidden", all(
        r["id"] != first_id for r in mcp.search("FerryOriginal")
    ))
    record(report, "history_visible", any(
        r["id"] == first_id and r["status"] == "superseded"
        for r in mcp.search("FerryOriginal", include_history=True)
    ))

    report["phase"] = "conflict"
    items = [
        confirmed(brain, "daybreak", "日切时间", "日切统一在零点执行。"),
        confirmed(brain, "daybreak", "日切时间", "日切统一在八点执行。"),
    ]
    ids = {r["id"] for r in items}
    record(report, "conflict_both", len(ids) == 2 and all(
        mcp.call("read", id=i)["status"] == "conflict" for i in ids
    ))
    record(report, "conflict_not_current", all(
        hit["status"] == "conflict" for hit in mcp.search("日切时间") if hit["id"] in ids
    ))

    report["phase"] = "evidence"
    path = root / "anchor.txt"
    path.write_text("format=1\nwindow=15\nexport=yes\n", encoding="utf-8")
    row = confirmed(brain, "batch", "批处理窗口", "批处理窗口为十五分钟。", path=path.name, start=2, end=2)
    target = row["id"]
    record(report, "source_initial", mcp.call("read", id=target)["status"] == "confirmed")
    path.write_text("format=1\nwindow=45\nexport=yes\n", encoding="utf-8")
    modified = mcp.call("read", id=target)
    record(report, "source_changed", modified["status"] == "changed" and modified["body"] == row["body"])
    record(report, "changed_not_current", all(
        r["status"] == "changed" for r in mcp.search("批处理窗口") if r["id"] == target
    ))
    path.unlink()
    record(report, "source_missing", mcp.call("read", id=target)["status"] == "missing")


def evaluate(report, folder):
    """工程 A 和 B 故意使用相同的逻辑名称，B 含唯一标记。"""
    report["phase"] = "fixture"
    run = secrets.token_hex(5)
    project, foreign = "eval-a-" + run, "eval-b-" + run
    report["projects"] = [project, foreign]
    root, other = folder / "a", folder / "b"
    root.mkdir()
    other.mkdir()
    brain = Brain(project, root)
    peer = Brain(foreign, other)
    records = [
        confirmed(brain, "rule-" + str(i), title, body)
        for i, (title, body, _) in enumerate(FIXTURES)
    ]
    record(report, "seed_confirmed", all(r["state"] == "confirmed" for r in records))
    decoy = confirmed(peer, "rule-0", FIXTURES[0][0], FOREIGN_MARK + " " + FIXTURES[0][1])
    report["phase"] = "project_guard"
    try:
        brain.read(decoy["id"])
    except ValueError:
        record(report, "api_cross_read", True)
    else:
        record(report, "api_cross_read", False)
    report["phase"] = "startup"
    with MCP(project, root) as mcp:
        info = mcp.rpc("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "fixture-audit", "version": "1.0"},
        })["result"]
        record(report, "initialize", info["protocolVersion"] == "2025-06-18" and "tools" in info["capabilities"])
        mcp.rpc("notifications/initialized", {}, notify=True)
        tools = mcp.rpc("tools/list", {})["result"]["tools"]
        names = {tool["name"] for tool in tools}
        record(report, "readonly_surface", {"read", "search"} <= names and not names.intersection(
            {"remember", "review", "write", "capture", "delete", "forget"}
        ))
        ranking(report, mcp, project, records)
        report["phase"] = "isolation"
        record(report, "foreign_direct", mcp.denied("read", id=decoy["id"]))
        record(report, "foreign_override", mcp.denied("search", project=foreign, query=FOREIGN_MARK))
        record(report, "foreign_history", scope_ok(mcp.search(FOREIGN_MARK, include_history=True), project))
        record(report, "valid_after_denial", mcp.call("read", id=records[0]["id"])["body"] == records[0]["body"])
        lifecycle(report, mcp, brain, root)
    report["phase"] = "restart"
    with MCP(project, root) as fresh:
        fresh.rpc("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "fixture-audit", "version": "1.0"},
        })
        fresh.rpc("notifications/initialized", {}, notify=True)
        item = fresh.call("read", id=records[-1]["id"])
        record(report, "mcp_restart", item["body"] == records[-1]["body"] and item["status"] == "confirmed")
    report["phase"] = "complete"


def main():
    """仅输出一个 JSON 对象。错误保留阶段和类型，避免倾印运行时环境。"""
    dataset = json.dumps([FIXTURES, PARAPHRASES], ensure_ascii=False).encode()
    report = {
        "dataset_sha256": hashlib.sha256(dataset).hexdigest(),
        "phase": "tmp",
        "checks": {},
        "scope": "synthetic-stdio-24+8",
    }
    try:
        scratch = Path(os.environ.get("TMPDIR") or "tmp").resolve()
        if not scratch.is_relative_to(Path.cwd().resolve()):
            raise ValueError("OUTSIDE_LAB")
        with TemporaryDirectory(prefix="kb-eval-", dir=scratch) as folder:
            evaluate(report, Path(folder).resolve())
    except Exception as exc:
        report["error"] = type(exc).__name__
        if isinstance(exc, RuntimeError) and str(exc).startswith("MCP_"):
            report["protocol_error"] = str(exc)[:64]
        trace = exc.__traceback__
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                report["line"] = trace.tb_lineno
            trace = trace.tb_next
    report["failures"] = [k for k, v in report["checks"].items() if not v]
    report["ok"] = report["phase"] == "complete" and "error" not in report and not report["failures"]
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
