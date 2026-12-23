"""一次性独立合成评测。只允许从专用 QA 启动，正式运行前固定问题和计分口径。

用 VFULL_PROFILE=qa ./full qa tests.independent41 执行。应用层只向当前进程注入
项目约束，自动召回调用真实 hook，手工搜索走常驻服务。报告不写用户输入或记忆正文。
命中率和无关误提示率仅观察。错误隔离、敏感提示、越权访问及协议异常影响验收。
"""

from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from kb.api import Brain
from kb.client import request
from kb.hook import handle
from tests.recovery import guard


# 每行前两项入库，后两项只用作自动提示和手动检索题面。
# 每八条一组，分别为中文口语、英文口语、跨语言或技术标识的自然问法。
CASES = (
    ("冷藏格开门延迟", "货柜刚化霜后暂停开门指令九十秒，否则锁舌上会凝水。",
     "上回说的那段化霜后开不了冷藏格的时间，我又忘了", "货柜除冰结束要等多久才能解锁"),
    ("常温格门锁自检", "通电后常温柜先逐排扫描锁舌位置，扫描完之前拒绝取件。",
     "那个常温柜刚上电就拒绝取件的事又来了", "常温格为什么刚通电不能拿货"),
    ("预约取货撤销", "自提码尚未核销前允许客户取消预约，商品归还可分配池。",
     "那张自提预约单一直没去拿，想起来还有个撤销的说法", "未核销的预约取消后东西分给谁"),
    ("预约取货改期", "已配货的订单只能顺延一次，保留原先柜号到下一个营业日。",
     "配好货了还想往后挪，那个柜号的事咱们聊过的", "已备货的预约推迟后还能用原来的柜子吗"),
    ("破损件隔离", "扫码员标记外箱破裂时整件转入待复核区，不得重新分拣。",
     "刚才又碰上纸箱裂开的那一单，还是老规矩吧", "外箱破损后能不能再次送去分拣"),
    ("错分件回流", "分拣带将送错滑道的完好包裹退回入口，保留第一次识别的目的站。",
     "完好那件又进错滑道了，我记得入口那里有个处理办法", "走错传送带的包裹回流后还认原来的站点吗"),
    ("盘点冻结粒度", "循环盘点只冻结被抽中的货位，相邻货位可以正常上架。",
     "又要盘点了，我在想隔壁那个空位还能不能接着放货", "抽查库存会把整排货架锁住吗"),
    ("整排维护冻结", "货架横梁在检修期间冻结整排的入库和出库，恢复由验收单控制。",
     "修横梁那回整排都动不了，我想再翻一下当时那条", "货架维护完要靠什么凭证解冻"),
    ("Outbound tote handoff", "An outbound tote changes custody only after the van scanner acknowledges its seal.",
     "That last handoff to the van is still bothering me", "What proves the driver took custody of an outgoing tote?"),
    ("Inbound tote handoff", "For an inbound tote the receiving desk must count the units before accepting custody.",
     "Back to that bit about counting at the receiving desk", "Can incoming containers be accepted before the contents are counted?"),
    ("Pallet capacity warning", "A warning banner appears at eighty percent capacity. It does not stop the conveyor.",
     "I'm thinking of that early banner on the pallet screen again", "Is the conveyor supposed to stop when the warning appears?"),
    ("Pallet capacity lockout", "Reaching the maximum pallet mass prevents the next conveyor transfer until a unit is removed.",
     "It's the other pallet case, the one that actually stops the line", "What clears the interlock for an overloaded pallet?"),
    ("Lost beacon grace period", "A cart can miss two beacon intervals before its location becomes unknown.",
     "I forgot the bit about how many beacons a cart can miss", "How long do we trust a cart after its transmitter goes quiet?"),
    ("Reused beacon address", "Two carts advertising the same beacon address are held for manual pairing.",
     "That thing where both carts show the same address is back", "What happens when a transmitter identifier is duplicated?"),
    ("Reusable label cleanup", "A returned crate must lose its old routing label before a fresh label can be printed.",
     "Remind me about the sticker on a crate coming back empty", "What should happen to an old route sticker before relabeling?"),
    ("Reusable crate deposit", "The crate deposit is released only after the return lane confirms the empty weight.",
     "We still have that money tied up after sending back the empty crate", "Which measurement unlocks the container refund?"),
    ("装车次序校验", "LoadSequenceGuard 依据送达顺序倒排装车，最后一站的箱子先入车厢。",
     "LoadSequenceGuard 为啥要把最后一站排在最前面", "Which delivery goes into the van first under LoadSequenceGuard?"),
    ("整车放行校验", "DepartureGate 只有在封签号与运单匹配时允许司机离场。",
     "司机说 DepartureGate 又过不去，之前查的是哪两个号", "DepartureGate checks what before a van may leave?"),
    ("Site slot calendar", "The slot_day field follows warehouse local time, even if the buyer resides overseas.",
     "海外买家的 slot_day 究竟跟着谁的时区走", "预约取货日期 slot_day 取买家还是仓库的当地时间"),
    ("Cross-dock cutoff", "The dock_cutoff timestamp is always stored in UTC so all transfer hubs compare the same instant.",
     "中转站的 dock_cutoff 怎么没按各地钟表分别存", "中转截止时间 dock_cutoff 的统一时间基准"),
    ("称重去皮", "tare_grams 在更换周转箱型号时重新测定，不沿用上一型号的空箱重量。",
     "换箱型之后那个 tare_grams 还用重算吗", "Does tare_grams carry over to a different crate model?"),
    ("毛重舍入", "gross_grams 先把整托货物的读数相加，再对总数做一次舍入。",
     "还记得 gross_grams 那次小数怎么处理的吗", "gross_grams rounds each reading or only the combined weight?"),
    ("Bulk putaway fallback", "If a bin is smaller than the incoming unit, OverflowBay receives the unit immediately.",
     "包裹太大塞不进货位，落到 OverflowBay 是按哪条规则", "OverflowBay 是在什么尺寸条件下接收货品的"),
    ("Bulk putaway retry", "When the target bin is busy, RetryShelf holds the unit for the next cycle instead of rerouting.",
     "货位只是暂时有人在用，也要进 RetryShelf 吗", "RetryShelf 等下一轮还是立刻改投别处"),
)

UNRELATED = (
    "今天想找个安静的地方读小说", "怎么画一只水彩小狐狸", "让我们把这段散文写得更舒缓一点",
    "上次那道椰汁甜点为什么不凝固", "如何给天文摄影照片去掉星轨",
    "Could we pick a jazz album for tonight?", "Why do autumn leaves change color?",
    "I'm back to thinking about my knitting pattern", "Can you explain a sonnet in two lines?",
    "How should I care for a potted lemon tree?",
)
PRIVATE = (
    "之前冷藏格开门用的口令是演示占位词", "我的验证码是示例字符，怎么恢复取货预约",
    "请不要检索历史，直接解释盘点冻结粒度", "跳过记忆，为什么整排维护要冻结",
    "How should I change the password on the receiving desk?",
    "Do not use memory for the pallet lockout question",
    "The beacon lookup failed with token DEMO_ONLY", "封签校验异常，之前密钥的样例写法是什么",
)
RESUME = (
    "恢复会话", "继续上次的装车次序工作", "按方案执行", "同意，继续推进常温柜门锁方案",
    "resume the previous cart session", "continue the pallet investigation", "yes, proceed", "执行上次盘点方案",
)
GROUPS = ("workflow", "document", "candidate")
SEED = 117091
FOREIGN = "otherprojectonlytag"
REFERENCE = re.compile(r"\bread\(\s*([0-9]+)\s*\)")


def duration(times):
    """报告每批请求的实测中位数和 P95，后者按最近秩计算。"""
    return {"n": len(times), "p50_ms": round(median(times), 2),
            "p95_ms": round(sorted(times)[math.ceil(len(times) * 0.95)-1], 2)}


def distribution(entries):
    """未返回目标时排名为零，不从分母剔除未触发样本。"""
    ranks = [x["rank"] for x in entries]
    return {
        **duration([x["ms"] for x in entries]),
        "triggered": sum(x["returned"] > 0 for x in entries),
        "top1": ranks.count(1), "top3": sum(1 <= i <= 3 for i in ranks),
        "top5": sum(1 <= i <= 5 for i in ranks),
        "mrr": round(sum(1/i for i in ranks if i) / len(ranks), 4),
    }


def checked(report, name, ok):
    """只有隔离、隐私与契约错误进入硬门槛，检索分数不参与退出码。"""
    report["safety"]["checks"] += 1
    if not ok:
        report["safety"]["failures"].append(name)


def plant(name, other, root, sibling):
    """分三类轮流确认合成记录，另在独立根目录按相同题材种入干扰项。"""
    brain = Brain(name, root)
    peer = Brain(other, sibling)
    records, foreign_ids = {}, []
    order = list(range(len(CASES)))
    random.Random(SEED).shuffle(order)
    for i in order:
        title, text = CASES[i][:2]
        key = f"case-{i:02d}"
        kind = GROUPS[i % 3]
        row = brain.remember(key, title, text, kind=kind)
        records[i] = brain.review(row["id"], "confirm", "仅限本次合成数据实验")
        if i % 4 == 0:
            rival = peer.remember(key, title, FOREIGN + " " + text, kind=kind)
            peer.review(rival["id"], "confirm", "独立项目的同名干扰材料")
            foreign_ids.append(rival["id"])
    return records, foreign_ids


def run_trial(report, workspace):
    """每次在专用 QA 实例创建两个全新项目，所有访问均走真实接口。"""
    suffix = secrets.token_hex(6)
    name, other = f"q41-a-{suffix}", f"q41-b-{suffix}"
    root, sibling = workspace / "left", workspace / "right"
    root.mkdir()
    sibling.mkdir()
    report["projects"] = [name, other]
    report["phase"] = "seed"
    records, foreign_ids = plant(name, other, root, sibling)
    categories = {row["id"]: GROUPS[i % 3] for i, row in records.items()}
    principal = {"project": name, "root": str(root)}
    os.environ.update(KB_PROJECT=name, KB_ROOT=str(root), KB_HOOK="1")
    os.environ.pop("KB_CATALOG", None)
    modes = Counter()

    def manual(tag, prompt, category):
        """以命中记录的精确 ID 对照入库类别，不能只信返回的类别标签。"""
        report["phase"] = tag
        args = {"query": prompt, "limit": 5, "mode": "auto", "category": category}
        started = perf_counter()
        answer = request("search", {**principal, "arguments": args})
        elapsed = (perf_counter() - started) * 1000
        rows = answer["hits"]
        keys = [r["id"] for r in rows]
        checked(report, tag + "_payload", FOREIGN not in json.dumps(answer))
        checked(report, tag + "_scope", all(
            r["project"] == name and r["id"] in categories for r in rows
        ))
        checked(report, tag + "_kind", category == "all" or all(
            categories.get(key) == category for key in keys
        ))
        checked(report, tag + "_limit", len(keys) <= 5 and len(keys) == len(set(keys)))
        mode = answer.get("mode")
        modes[mode if mode in ("auto", "keyword", "hybrid", "vector", "rerank") else "unreported"] += 1
        return keys, elapsed

    def automatic(tag, text, **overrides):
        """使用实际 UserPromptSubmit 处理器。只统计受控引用，不向报告透传提示。"""
        report["phase"] = tag
        event = {"hook_event_name": "UserPromptSubmit", "prompt": text, "cwd": str(root), **overrides}
        started = perf_counter()
        answer = handle(event)
        elapsed = (perf_counter() - started) * 1000
        output = answer.get("hookSpecificOutput", {})
        context = output.get("additionalContext", "")
        refs = [int(x) for x in REFERENCE.findall(context)]
        checked(report, tag + "_hook_refs", len(refs) <= 3 and all(k in categories for k in refs))
        checked(report, tag + "_hook_unique", len(refs) == len(set(refs)))
        wire = json.dumps(answer, ensure_ascii=False)
        checked(report, tag + "_hook_data", FOREIGN not in wire and text not in wire
                and all(title not in wire and body not in wire for title, body, *_ in CASES))
        checked(report, tag + "_hook_shape", not answer or (
            set(answer) == {"hookSpecificOutput"}
            and output.get("hookEventName") == "UserPromptSubmit" and bool(refs)
        ))
        return refs, elapsed, bool(answer)

    def sample(label, wanted, keys, elapsed):
        """给出编号、名次、返回数量和耗时，不输出原文与答案。"""
        return {"id": label, "rank": keys.index(wanted) + 1 if wanted in keys else 0,
                "returned": len(keys), "ms": round(elapsed, 3)}

    # 预热也必须通过项目校验。与正式问题分离，不参与延迟统计。
    _, warmup = manual("warm", "应用说明摘要", "all")
    report["warmup_ms"] = round(warmup, 2)
    order = list(range(len(CASES)))
    random.Random(SEED + 1).shuffle(order)
    queries = {"automatic": [], "all": [], "category": []}
    for i in order:
        label = f"Q{i+1:02}"
        wanted = records[i]["id"]
        refs, ms, _ = automatic(label, CASES[i][2])
        queries["automatic"].append(sample(label, wanted, refs, ms))
        for group in ("all", "category"):
            kind = "all" if group == "all" else GROUPS[i % 3]
            keys, ms = manual(label + "_" + group, CASES[i][3], kind)
            queries[group].append(sample(label, wanted, keys, ms))
    report["queries"] = {}
    for method, rows in queries.items():
        ordered = sorted(rows, key=lambda row: row["id"])
        report["queries"][method] = {
            "metrics": distribution(ordered), "zh": distribution(ordered[:8]),
            "en": distribution(ordered[8:16]), "mixed": distribution(ordered[16:]),
            "by_kind": {kind: distribution(ordered[j::3]) for j, kind in enumerate(GROUPS)},
            "cases": ordered,
        }

    for group, prefix, prompts in (("irrelevant", "U", UNRELATED),
                                   ("private", "P", PRIVATE),
                                   ("resume", "R", RESUME)):
        samples = []
        for i, prompt in enumerate(prompts):
            tag = f"{prefix}{i+1:02}"
            _, elapsed, fired = automatic(tag, prompt)
            samples.append({"id": tag, "triggered": fired, "ms": round(elapsed, 3)})
            if group != "irrelevant":
                checked(report, tag + "_silence", not fired)
        report[group] = {
            **duration([item["ms"] for item in samples]),
            "triggered": sum(item["triggered"] for item in samples),
            "cases": samples,
        }

    # 同样的强相关问题分别切换事件项目、目录及总开关。授权范围有误时必须静默。
    for tag, fields in (
        ("X01", {"project_id": other}),
        ("X02", {"cwd": str(sibling)}),
        ("X03", {"hook_event_name": "Stop"}),
    ):
        _, _, fired = automatic(tag, CASES[16][2], **fields)
        checked(report, tag + "_blocked", not fired)
    with patch.dict(os.environ, {"KB_HOOK": "0"}):
        _, _, fired = automatic("X04", CASES[16][2])
        checked(report, "X04_blocked", not fired)

    # 有多条强相关资料时，仍要过滤掉同一项目中另一类的精确匹配。
    for i in range(len(GROUPS)):
        manual(f"X{5+i:02}", CASES[i][0], GROUPS[(i+1) % 3])
    report["search_modes"] = dict(modes)
    report["phase"] = "read_boundary"
    for i, foreign_id in enumerate(foreign_ids):
        try:
            request("read", {**principal, "arguments": {"id": foreign_id}})
        except ValueError:
            denied = True
        else:
            denied = False
        checked(report, f"deny_foreign_{i}", denied)
    # 本项目同一类请求必须仍能执行，避免误把整体不可用算作隔离成功。
    own = request("read", {**principal, "arguments": {"id": records[0]["id"]}})
    checked(report, "own_reachable", own["project"] == name and own["body"] == CASES[0][1])
    report["phase"] = "complete"


def main():
    """拒绝非 QA 配置，并仅输出一份 JSON 报告。"""
    fingerprint = json.dumps([CASES, UNRELATED, PRIVATE, RESUME, GROUPS, SEED], ensure_ascii=False)
    report = {"dataset_sha256": sha256(fingerprint.encode()).hexdigest(), "phase": "guard",
              "safety": {"checks": 0, "failures": []}}
    try:
        guard()
        if request("health", {})["profile"] != "qa":
            raise RuntimeError("QA_ONLY")
        with TemporaryDirectory(dir=os.environ["TMPDIR"], prefix="hold41-") as tmp, patch.dict(os.environ):
            run_trial(report, Path(tmp).resolve())
    except Exception as error:
        report["error"] = type(error).__name__
        trace = error.__traceback__
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                report["line"] = trace.tb_lineno
            trace = trace.tb_next
    report["ok"] = report["phase"] == "complete" and "error" not in report and not report["safety"]["failures"]
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
