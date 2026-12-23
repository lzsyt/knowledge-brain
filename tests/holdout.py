"""合成留出集，仅供定版后一次性验证。独立于研发回归集，无真实资料。

在实验根目录执行 python -B -m tests.holdout。结果只含评测量、题号与名次。
运行前冻结题目，运行后请保留原始报告，避免按这些问题调整参数。
"""

import hashlib
import json
import os
from pathlib import Path
import random
import secrets
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from kb.api import Brain
from tests.acceptance import FOREIGN_MARK, MCP, confirmed, scope_ok, stats


# 虚构的数字博物馆工程规则。每行一条决策，两个问题指向同一条结论。
# 标题、依据、常规问法、改写问法。仅标题和依据进入被测系统。
CASES = (
    ("年代区间展示", "陶器记录仅有朝代时，在时间轴上绘制整段范围，禁止取中点假装出土年份。",
     "陶器的年代区间在时间轴上如何展示", "藏品所属时期很模糊时，能挑某一年作为准确日期吗"),
    ("器物组合编号", "成套茶具的底座和盖子虽可分离，仍挂在同一母件下，各有独立后缀。",
     "成套茶具的底座和盖子如何编号", "一组收藏品拆成几个零件，系统怎样标出它们是一家"),
    ("旧名检索", "藏品改名后将旧称放入别名表，外部书目仍可按旧称定位当前条目。",
     "藏品改名后是否还能用旧名检索", "读者只知道过去的叫法，怎么查到今天的资料"),
    ("作者归属争议", "画卷作者存在不同鉴定意见时并列署名与引文，禁止按最近投稿直接裁决。",
     "画卷作者的鉴定意见不一时怎样署名", "研究者对作品出自谁手看法相反，应该听最后一人的吗"),
    ("印章反向阅读", "篆刻展示页保留原始印面，允许观众临时水平翻转以辨认文字。",
     "印章展示页如何反向阅读文字", "方寸间的字左右颠倒，参观者能把它镜像过来吗"),
    ("残字转录", "铭文中无法辨认的单字用方框占位，推测的读法必须写在旁注。",
     "转录铭文时无法辨认的单字怎么处理", "古代刻文有几处破损，可以把猜出来的内容填进正文吗"),
    ("釉色比对", "比较相似瓷片时只选带校色卡且光源一致的样本，避免色温差异误导判断。",
     "釉色比对时需要哪些拍摄条件", "想分辨两件东西的颜色究竟差在哪儿，哪些照片才可靠"),
    ("修复前后视图", "油画修复完成后，页面提供双栏对照，左栏始终锁定干预之前的影像。",
     "油画修复前后视图的左栏是什么", "清洗补绘完成后，原来的模样会摆在屏幕哪边"),
    ("展柜湿度断点", "环境曲线超过十分钟没有传感器采样时留白，不能用直线补齐。",
     "展柜湿度断点超过十分钟能否用直线补齐", "仪表很久没送来读数，统计图要不要连上空缺两端"),
    ("临时闭馆路线", "某个展厅因布展临时关闭时，导览图绕开该厅，行程收藏仍保留原有站点。",
     "展厅临时关闭后导览路线和收藏怎么处理", "场地正在换陈列进不去，会从我存好的参观计划里消失吗"),
    ("轮椅通行约束", "无障碍导航禁止经过台阶，优先选择坡道；电梯停运时重新规划。",
     "轮椅导航会经过台阶吗", "腿脚不便的访客如何避开楼梯抵达下一站"),
    ("借展到期", "合作机构的借展合同到期后撤下展厅页面，首页推荐同时移除，目录信息继续保留。",
     "借展合同到期后首页推荐和目录怎么办", "向别的馆临时要来的物件该还了，网上还留哪些记录"),
    ("导览音轨切换", "讲解切换语言时根据段落编号续播，不沿用上一种语言的秒数。",
     "导览切换语言后是按段落还是按秒数续播", "听到一半把中文换成法语，应当从什么位置接着听"),
    ("童声旁白授权", "儿童配音的许可限定馆内终端，手机网页只展示配套字幕。",
     "童声旁白能否在手机网页播放", "在展馆外用自己的设备能听到小朋友录的介绍吗"),
    ("出土位置模糊化", "公开地图只标到县级，精确遗址坐标仅供获批的研究人员在内网查看。",
     "出土位置在公开地图上显示多精确", "普通人能看到文物被挖出来的具体经纬度吗"),
    ("访客留言公示", "纸质访客簿扫描入库后，线上展示须遮挡手写姓名，只保留正文。",
     "公示访客留言时如何处理手写姓名", "参观者的感想被搬到网上，大家能知道是谁写的吗"),
)

MODES = ("keyword", "vector", "hybrid")
ORDER_SEED = 21807


def summary(rows):
    """保留逐题名次以及预热后的往返耗时，未进前五记零。"""
    result = stats(rows)
    times = [ms for _, _, ms in rows]
    result.update(
        median_ms=round(median(times), 2),
        maximum_ms=round(max(times), 2),
        latency_ms={q: round(ms, 2) for q, _, ms in rows},
    )
    return result


def run(report, folder):
    """用同题异项目的干扰资料检验项目边界，不依赖内部表和实现。"""
    suffix = secrets.token_hex(5)
    local, other = "hold-a-" + suffix, "hold-b-" + suffix
    report["projects"] = [local, other]
    roots = [folder / name for name in ("a", "b")]
    for root in roots:
        root.mkdir()
    brain, peer = Brain(local, roots[0]), Brain(other, roots[1])
    targets, foreign = {}, set()
    order = list(range(len(CASES)))
    random.Random(ORDER_SEED).shuffle(order)
    report["phase"] = "seed"
    for i in order:
        title, body, _, _ = CASES[i]
        topic = f"archive-{i+1:02}"
        # 交错写入，降低项目与主键次序相关造成的干扰。
        for group in ([peer, brain] if i % 2 else [brain, peer]):
            own = group is brain
            row = confirmed(group, topic, title, body if own else body + " " + FOREIGN_MARK)
            if row["state"] != "confirmed" or row["project"] != (local if own else other):
                raise RuntimeError("FIXTURE_STATE")
            if own:
                targets[i] = row["id"]
            else:
                foreign.add(row["id"])
    own_ids = set(targets.values())
    if len(own_ids) != len(CASES) or len(foreign) != len(CASES) or own_ids.intersection(foreign):
        raise RuntimeError("FIXTURE_IDS")

    with MCP(local, roots[0]) as client:
        report["phase"] = "handshake"
        result = client.rpc("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "blind-eval", "version": "1.0"},
        })["result"]
        if result.get("protocolVersion") != "2025-06-18":
            raise RuntimeError("PROTOCOL_VERSION")
        client.rpc("notifications/initialized", {}, notify=True)
        observed = report["isolation"] = {
            "blocked_read": client.denied("read", id=min(foreign)),
            "blocked_override": client.denied("search", project=other, query=FOREIGN_MARK),
            "frames": 0, "hits": 0, "foreign_hits": 0, "invalid_frames": [],
        }

        def query(label, mode, prompt):
            """仅测一次搜索 RPC 的耗时，隔离校验和名次计算不参与计时。"""
            key = f"{mode}/{label}"
            report["phase"] = key
            begin = perf_counter()
            hits = client.search(prompt, mode=mode)
            ms = (perf_counter() - begin) * 1000
            observed["frames"] += 1
            observed["hits"] += len(hits)
            invalid = [r for r in hits if r.get("project") != local or r.get("id") not in own_ids
                       or FOREIGN_MARK in json.dumps(r)]
            observed["foreign_hits"] += len(invalid)
            if invalid or not scope_ok(hits, local) or any(r.get("status") != "confirmed" for r in hits):
                observed["invalid_frames"].append(key)
                return [], ms
            return [r["id"] for r in hits], ms

        # 共用同一个 MCP 进程，每个模式先各做一次不计分的热身。
        for mode in MODES:
            _, ms = query("warmup", mode, "展览系统有哪几类浏览功能")
            report["warmup_ms"][mode] = round(ms, 2)

        measurements = {mode: {"normal": [], "paraphrase": []} for mode in MODES}
        questions = [(i, j) for i in range(len(CASES)) for j in (2, 3)]
        random.Random(ORDER_SEED + 1).shuffle(questions)
        for index, (i, j) in enumerate(questions):
            kind, prefix = ("normal", "Q") if j == 2 else ("paraphrase", "P")
            label = prefix + f"{i+1:02}"
            # 轮转查询顺序。每道题完整评估三种模式，避免某个模式固定占据首位。
            offset = index % len(MODES)
            for mode in MODES[offset:] + MODES[:offset]:
                ids, ms = query(label, mode, CASES[i][j])
                rank = ids.index(targets[i]) + 1 if targets[i] in ids else 0
                measurements[mode][kind].append((label, rank, ms))
        for mode, groups in measurements.items():
            report["metrics"][mode] = {k: summary(v) for k, v in groups.items()}
            report["metrics"][mode]["all"] = summary(groups["normal"] + groups["paraphrase"])
        observed["ok"] = (
            observed["blocked_read"] and observed["blocked_override"]
            and not observed["invalid_frames"]
            and observed["frames"] == len(MODES) * (2 * len(CASES) + 1)
        )
    report["phase"] = "complete"


def main():
    """完成与隔离状态单列，不为未知的留出成绩设置事后阈值。"""
    dataset = json.dumps(CASES, ensure_ascii=False).encode()
    report = {
        "dataset_sha256": hashlib.sha256(dataset).hexdigest(),
        "order_seed": ORDER_SEED, "scope": "synthetic-blind-16x2-stdio",
        "modes": MODES, "phase": "tmp", "warmup_ms": {}, "metrics": {},
    }
    try:
        scratch = Path(os.environ.get("TMPDIR") or "tmp").resolve()
        if not scratch.is_relative_to(Path.cwd().resolve()):
            raise ValueError("OUTSIDE_LAB")
        with TemporaryDirectory(prefix="kb-blind-", dir=scratch) as temp:
            run(report, Path(temp).resolve())
    except Exception as exc:
        report["error"] = type(exc).__name__
        trace = exc.__traceback__
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                report["line"] = trace.tb_lineno
            trace = trace.tb_next
    report["completed_and_isolated"] = (
        report["phase"] == "complete" and "error" not in report and report["isolation"]["ok"]
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["completed_and_isolated"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
