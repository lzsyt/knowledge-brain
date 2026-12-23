"""VFull 独立黑盒验收。仅在隔离实验库执行一次 python -m tests.full_acceptance。

运行前设置 TMPDIR 指向专用测试临时区。仅写入随机命名的合成项目，不读取现有数据。
首轮报告应原样保留。固定 20 条决策、1 条长文，22 对直接问法和近义改写。
检索按精确修订 ID 计分。改写、时延和否定条件分别披露，不因分数调整原始题集。
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import random
import secrets
from statistics import median
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter

from kb.api import Brain
from tests.acceptance import MCP, FOREIGN_MARK, confirmed, record, scope_ok, stats


# 全部为虚构系统决策。前两列入库，后两列仅用于提问。近义问法不作为检索提示入库。
CASES = (
    ("录音棚轨道合并", "正式发布的访谈只有嘉宾同意后才可以把嘉宾和主持人的声道混成单轨。",
     "正式访谈的录音轨道合并要谁同意", "上线前将两路人声做成一条，得先获得哪方许可"),
    ("录音棚轨道预览", "尚未对外发布的访谈允许临时混合试听，不允许把试听版本上传发行库。",
     "未发布的访谈可以临时混合试听吗", "对话节目还在内部审片阶段，能先听一下两人声音叠起来的效果吗"),
    ("静音区间保留", "课程中的答题等待段必须保留静音，不能被通用剪辑器当作废片裁掉。",
     "答题等待段的静音区间可以裁掉吗", "给学员留下思考时间时，自动去掉无声片段会不会破坏要求"),
    ("静音区间删除", "没有讲解的片头空白超过六秒时自动剪掉，只对片头生效。",
     "片头静音区间超过几秒会自动删除", "开场一直没人说话，要等多久才能让工具把这段去掉"),
    ("字幕字体替换", "缺少节目指定的字体时改用授权的黑体，并附上缺字列表供编辑核查。",
     "字幕字体替换后要附上什么列表", "样式资源找不到时，排版人员怎样知道哪些字符没能呈现"),
    ("字幕人工复核", "语音转写遇到姓名时必须由编辑对照嘉宾名单核查，自动纠错词典不作最终依据。",
     "字幕中姓名必须对照什么复核", "听写出来的人名由程序改过一遍后，还需要谁来把关"),
    ("音频剪辑撤销", "单次剪切只恢复所在片段的时间边界，其他轨道的独立变更原样保留。",
     "撤销单次音频剪切会影响其他轨道吗", "把刚才截掉的一小段找回来，会连带抹掉别处的修改吗"),
    ("封面裁切中心", "竖屏海报缩成方形封面时，若已人工标出人物焦点就不按几何中心裁切。",
     "标出人物焦点的封面仍按几何中心裁切吗", "从长条宣传画生成方图时，怎样避免主角因为居中取景被截断"),
    ("演出单跨日排序", "午夜之后、凌晨四点以前开场的演出排在前一营业日末尾。",
     "凌晨三点开场的演出按哪个营业日排序", "夜场过了零点才开演，节目表算在今天还是昨天"),
    ("地域版权下架", "某地区的网络播放许可失效后，仅该地区隐藏播放入口，其他地区不跟随下架。",
     "单个地区版权失效会导致其他地区下架吗", "一个市场的播出权到期，全球用户都会失去观看按钮吗"),
    ("Draft transcript merge", "A draft transcript may be merged without a reviewer when only punctuation changed.",
     "Can punctuation changes merge in a draft transcript without a reviewer?",
     "For unfinished captions, must someone approve a fix that only replaces a comma?"),
    ("Published transcript merge", "A published transcript must receive editorial approval for every correction, even punctuation.",
     "Does a published transcript need approval for punctuation?",
     "Once the captions are live, can someone fix a comma without a second pair of eyes?"),
    ("Sample rate negotiation", "The mixer rejects tracks with incompatible sample rates rather than resampling on import.",
     "What does the mixer do with incompatible sample rates?",
     "Will the audio engine convert incoming recordings to a common frequency automatically?"),
    ("ChapterSeekIndex invalidation", "Rebuild ChapterSeekIndex when the editor inserts a chapter before an existing cue.",
     "When must ChapterSeekIndex be rebuilt?",
     "If a section is slipped in ahead of a bookmark, which lookup structure becomes obsolete?"),
    ("Stream resume marker", "Store the most recent completed scene number for resume, never a raw byte offset.",
     "Does stream resume use a byte offset or a scene number?",
     "After a viewer leaves, how do we know where to restart the movie?"),
    ("Live applause filter", "The live feed preserves all audience applause. Filtering is disabled during transmission.",
     "Is the applause filter enabled on the live feed?",
     "Should crowd clapping be suppressed while a performance is on air?"),
    ("Studio applause filter", "The studio master attenuates audience applause before preparing the podcast edition.",
     "How is audience applause treated for the studio podcast?",
     "Are cheers made quieter before releasing the on-demand audio version?"),
    ("FramePadding for previews", "Insert black frames at the end of a preview when the encoder needs an even frame count.",
     "Where does FramePadding add black frames to a preview?",
     "If the trailer has an odd number of pictures, which side gets the blank one?"),
    ("Subtitle cue overlap", "When two subtitle cues overlap, shift the later cue to the next free line and preserve timestamps.",
     "Do overlapping subtitle cues change timestamps?",
     "When two captions show at once, which one moves to a separate row?"),
    ("Poster asset retirement", "Retain obsolete poster artwork until all regional playlists that reference it expire.",
     "When may obsolete poster artwork be removed?",
     "Can a discarded promotional image be erased while a local lineup still links to it?"),
)
# 按正反条件混淆风险提前分组，排名与能否回答问题分别看待。
CONDITIONAL = {0, 1, 2, 3, 7, 9, 10, 11, 14, 15, 16}
ANCHORS = (
    (26117, "IrisGate447", "IrisGate447 标记光圈重校准完成，记录在镜头切换前最后一帧。",
     "IrisGate447 出现在镜头切换前哪一帧", "光圈重新校正结束的标志应该放在转场的什么位置"),
    (52119, "CobaltHandoff913", "CobaltHandoff913 records the last baton transfer to the night operator.",
     "Which transfer does CobaltHandoff913 record?", "How is the final shift change to overnight staff documented?"),
)
MODES = ("keyword", "hybrid", "rerank")
SEED = 436721
LENGTH = 52347


def make_long_document():
    """在确定的字符偏移放入两条独有证据，前段既无答案也无对应标识。"""
    text = "".join(
        f"巡检批次 {i:04d}。回放工位 {i % 13} 已核实场次 {i * 19 % 3211} 的编排单，并勾选本轮目录。"
        for i in range(1900)
    )
    text = text[:LENGTH]
    for offset, _, answer, _, _ in ANCHORS:
        text = text[:offset-1] + "\n" + answer + "\n" + text[offset + len(answer)+1:]
    if len(text) != LENGTH or any(text.count(a[1]) != 1 for a in ANCHORS):
        raise ValueError("FIXTURE_SIZE")
    return text


def digest(value):
    """题集指纹只依赖冻结的公开合成数据。"""
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def timing(values):
    """往返延迟不含本地断言，P95 按最近秩。"""
    return {"n": len(values), "p50_ms": round(median(values), 2),
            "p95_ms": round(sorted(values)[math.ceil(.95 * len(values)) - 1], 2)}


def initialize(client):
    """独立完成一次客户端握手，并检查只读工具边界。"""
    info = client.rpc("initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "full-acceptance", "version": "1.0"},
    })["result"]
    client.rpc("notifications/initialized", {}, notify=True)
    tools = client.rpc("tools/list", {})["result"]["tools"]
    names = {t["name"] for t in tools}
    return (
        info.get("protocolVersion") == "2025-06-18"
        and {"read", "search"} <= names
        and not names.intersection({"remember", "capture", "review", "delete", "forget", "write"})
        and all(t.get("annotations", {}).get("readOnlyHint", True) for t in tools)
    )


def seed(report, roots, projects, document):
    """同一项目的两个根交错写入；另一个项目登记同名主题作强干扰。"""
    first, second, other = [Brain(name, path) for name, path in zip(projects, roots)]
    try:
        Brain(projects[2], roots[0])
    except (ValueError, PermissionError):
        record(report, "duplicate_owner_denied", True)
    else:
        record(report, "duplicate_owner_denied", False)
        raise RuntimeError("ROOT_OWNERSHIP")
    primary, decoys = {}, {}
    permutation = list(range(len(CASES)))
    random.Random(SEED).shuffle(permutation)
    for i in permutation:
        title, body = CASES[i][:2]
        key = f"memo-{i:02d}"
        primary[i] = confirmed((first, second)[i % 2], key, title, body)
        if i % 3 == 0:
            decoys[i] = confirmed(other, key, title, FOREIGN_MARK + " " + body)
    t0 = perf_counter()
    long_row = confirmed(second, "annual", "交接与巡检流水", document)
    report["long"]["insert_and_confirm_ms"] = round(1000*(perf_counter() - t0), 2)
    return first, second, primary, decoys, long_row


def rank_trials(report, client, project, primary, long_row):
    """同题轮换模式，计分前各热身一次。中文、英文、长文和条件组独立报告。"""
    expected = {**primary, 20: long_row, 21: long_row}
    approved = {r["id"]: r for r in expected.values()}
    trials = [r[2:] for r in CASES] + [a[3:] for a in ANCHORS]
    samples = {mode: [] for mode in MODES}
    order = [(i, j) for i in range(len(trials)) for j in (0, 1)]
    random.Random(SEED + 1).shuffle(order)
    scope_failures = []
    results = report["long"]["locations"] = {}
    report["warmup_ms"] = {}

    def query(mode, question, token):
        """项目与修订不一致时报告整帧失败，禁止把越界命中计入正确结果。"""
        report["phase"] = f"{mode}/{token}"
        start = perf_counter()
        hits = client.search(question, mode=mode)
        elapsed = (perf_counter() - start) * 1000
        safe = scope_ok(hits, project) and all(
            h["id"] in approved and h["status"] == "confirmed"
            and all(h[key] == approved[h["id"]][key] for key in ("title", "version", "topic"))
            for h in hits
        )
        if not safe:
            scope_failures.append(report["phase"])
            return [], elapsed
        return hits, elapsed

    for mode in MODES:
        _, elapsed = query(mode, "工程操作手册的审阅", "warmup")
        report["warmup_ms"][mode] = round(elapsed, 2)
    for step, (i, j) in enumerate(order):
        token = f"{'QP'[j]}{i+1:02d}"
        shift = step % len(MODES)
        for mode in MODES[shift:] + MODES[:shift]:
            hits, ms = query(mode, trials[i][j], token)
            rank = next((k for k, h in enumerate(hits, 1) if h["id"] == expected[i]["id"]), 0)
            if i >= 20:
                marker = ANCHORS[i-20][1]
                located = bool(rank and marker in hits[rank-1]["body"])
                results[report["phase"]] = {"document_rank": rank, "localized": located}
                # 同一长文有两个不同答案，命中文档但摘错段落也按失配计算。
                if not located:
                    rank = 0
            samples[mode].append((token, rank, ms))
    report["scope"] = {"frames": 3 * (1 + len(order)), "invalid": scope_failures}
    record(report, "search_isolation", not scope_failures)
    report["metrics"] = {}
    for mode, rows in samples.items():
        summary = report["metrics"][mode] = {}
        for name, prefix in (("normal", "Q"), ("paraphrase", "P"), ("all", "")):
            data = [r for r in rows if r[0].startswith(prefix)]
            summary[name] = {**stats(data), **timing([r[2] for r in data])}
        for name, group in (("zh", range(10)), ("en", range(10, 20)), ("conditional", CONDITIONAL)):
            data = [r for r in rows if int(r[0][1:])-1 in group]
            summary[name] = {**stats(data), **timing([r[2] for r in data])}
    record(report, "hybrid_middle_tail_localized", all(
        results[f"hybrid/Q{i}"]["localized"] for i in (21, 22)
    ))
    report["hybrid_normal_target"] = report["metrics"]["hybrid"]["normal"]["top5"] >= 20


def check_pages(report, client, row, text):
    """检验跨分块读回完整性与局部字符偏移，不依赖服务端的校验字段。"""
    def fetch(position, size):
        page = client.call("read", id=row["id"], offset=position, limit=size)
        if any(row[k] != page[k] for k in ("id", "version", "project", "topic")):
            raise RuntimeError("PAGE_SCOPE")
        return page["body"]

    size = 2048
    reconstructed = "".join(fetch(i, size) for i in range(0, len(text), size))
    record(report, "page_reassembly", reconstructed == text)
    for k, (offset, *_rest) in enumerate(ANCHORS, 1):
        position = offset - 25
        record(report, f"page_at_anchor_{k}", fetch(position, 512) == text[position:position+512])


def parallel_reads(report, clients, primary, decoys):
    """启动三个真实 stdio 服务子进程，父进程每个线程只负责一个连接。"""
    fence = Barrier(3)
    iterations = 9

    def burst(client, index):
        """同步发起跨项目、跨根交错读取，逐条对照原文和项目。"""
        own = (primary, primary, decoys)[index]
        ids = sorted(own)
        times, failures = [], []
        try:
            for j in range(iterations):
                r = own[ids[(j+index) % len(ids)]]
                fence.wait(timeout=75)
                start = perf_counter()
                actual = client.call("read", id=r["id"])
                times.append((perf_counter() - start)*1000)
                if actual["status"] != "confirmed" or any(
                    actual[k] != r[k] for k in ("id", "project", "version", "body", "topic")
                ):
                    failures.append(j)
        except Exception:
            fence.abort()
            raise
        return times, failures

    with ThreadPoolExecutor(max_workers=3) as pool:
        batches = list(pool.map(burst, clients, range(3)))
    times = [x for batch, _ in batches for x in batch]
    report["concurrent"] = {
        **timing(times), "processes": len({c.proc.pid for c in clients}),
        "invalid": [errors for _, errors in batches],
    }
    record(report, "three_processes", report["concurrent"]["processes"] == 3)
    record(report, "parallel_read_isolation", len(times) == iterations*3 and not any(e for _, e in batches))


def evidence_checks(report, roots, stores, clients):
    """两个根使用同一相对文件名，确认一个根的修改不会污染另一根。"""
    docs = []
    for i, brain in enumerate(stores):
        path = roots[i] / "source.txt"
        path.write_text(f"header\nsource={i}\nfooter\n", encoding="utf-8")
        row = confirmed(brain, f"origin-{i}", f"证据核验第{i}项", f"该规则依据第{i}份独立样本。",
                        path=path.name, start=2, end=2)
        docs.append(row)

    def status(client):
        return [client.call("read", id=r["id"])["status"] for r in docs]

    record(report, "evidence_initial", all(status(c) == ["confirmed", "confirmed"] for c in clients[:2]))
    left = roots[0] / "source.txt"
    left.write_text("header\nsource=changed\nfooter\n", encoding="utf-8")
    record(report, "evidence_changed", all(status(c) == ["changed", "confirmed"] for c in clients[:2]))
    left.unlink()
    record(report, "evidence_missing", all(status(c) == ["missing", "confirmed"] for c in clients[:2]))
    record(report, "private_evidence", clients[2].denied("read", id=docs[1]["id"]))


def evaluate(report, tmpdir, text):
    """仅操作本轮新建的两个随机命名项目。排名结束后再构造失效样本。"""
    suffix = secrets.token_hex(6)
    a, b = "blind-a-" + suffix, "blind-b-" + suffix
    report["projects"] = [a, b]
    projects = [a, a, b]
    roots = [tmpdir / name for name in ("frontend", "studio", "neighbor")]
    for root in roots:
        root.mkdir()
    report["phase"] = "insert"
    first, second, primary, decoys, long_row = seed(report, roots, projects, text)
    report["phase"] = "init"
    with MCP(a, roots[0]) as client:
        record(report, "readonly_stdio", initialize(client))
        rank_trials(report, client, a, primary, long_row)
        report["phase"] = "pages"
        check_pages(report, client, long_row, text)
        report["phase"] = "exact_read"
        matches = []
        for i, row in sorted(primary.items()):
            actual = client.call("read", id=row["id"])
            matches.append(
                actual["project"] == a and actual["id"] == row["id"]
                and actual["version"] == row["version"] and actual["status"] == "confirmed"
                and actual["body"] == CASES[i][1]
            )
        record(report, "all_short_bodies", len(matches) == len(CASES) and all(matches))

    # 先释放加载模型的客户端，读并发的时延不计入启动时间。
    report["phase"] = "acl"
    with ExitStack() as ctx:
        clients = []
        for i, (project, root) in enumerate(zip(projects, roots)):
            c = ctx.enter_context(MCP(project, root))
            record(report, f"readonly_client_{i}", initialize(c))
            denied_id = decoys[0]["id"] if project == a else primary[0]["id"]
            foreign = b if project == a else a
            record(report, f"denied_id_{i}", c.denied("read", id=denied_id))
            record(report, f"denied_project_{i}", c.denied("search", query="preview", project=foreign))
            clients.append(c)
        report["phase"] = "parallel"
        parallel_reads(report, clients, primary, decoys)
        report["phase"] = "evidence"
        evidence_checks(report, roots, (first, second), clients)
    report["phase"] = "complete"


def main():
    """输出一个可核验的 JSON 对象，禁止回显正文、环境变量或数据库错误原文。"""
    text = make_long_document()
    report = {
        "scope": "full-frozen-synthetic-22x2",
        "dataset_sha256": digest([CASES, ANCHORS, text, SEED]),
        "long": {"characters": len(text), "anchors": [a[0] for a in ANCHORS]},
        "phase": "tmp", "checks": {},
    }
    try:
        scratch = Path(os.environ["TMPDIR"]).resolve(strict=True)
        with TemporaryDirectory(prefix="vfull-", dir=scratch) as folder:
            evaluate(report, Path(folder), text)
    except Exception as error:
        report["error"] = type(error).__name__
        if isinstance(error, RuntimeError) and str(error).startswith("MCP_"):
            report["protocol_error"] = str(error)[:64]
        trace = error.__traceback__
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                report["line"] = trace.tb_lineno
            trace = trace.tb_next
    report["failures"] = [k for k, ok in report["checks"].items() if not ok]
    report["ok"] = report["phase"] == "complete" and "error" not in report and not report["failures"]
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
