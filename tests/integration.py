"""仅由 VFULL_PROFILE=qa ./full qa tests.integration 启动，合成样例和数据库故障回归。"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from kb.api import Brain
from kb.model import encoder
from kb import retrieval


def rejected(call):
    """只有业务拒绝算通过，不把其他故障当成正确隔离。"""
    try:
        call()
    except ValueError:
        return True
    return False


def run(root):
    """并发、回滚、事件摄取、证据、主动提示、降级和索引恢复。"""
    checks = {}
    stats = {}
    project = "qa-" + secrets.token_hex(4)
    root = Path(root)
    env = dict(os.environ, KB_PROJECT=project, KB_ROOT=str(root), KB_HOOK="1", KB_ENCODER="hash")
    os.environ["KB_ENCODER"] = "hash"
    os.environ["KB_RERANKER"] = "off"
    b = Brain(project, root)
    checks["root_registration_lock"] = rejected(lambda: Brain(project, root.parent, readonly=True))
    (root/"subproject").mkdir()
    nested = Brain(project + "-sub", root/"subproject")
    (root/"subproject"/"rules.txt").write_text("threshold=42")
    checks["nested"] = (rejected(lambda: b.remember("n", "nested", "threshold", path="subproject/rules.txt"))
                        and nested.remember("n", "nested", "threshold", path="rules.txt")["verification"]["status"] == "match")
    checks["shared"] = rejected(lambda: Brain(project + "-dup", root))
    checks["unknown_read_only"] = rejected(lambda: Brain(project + "-none", root, readonly=True))
    ro = Brain(project, root, readonly=True)
    checks["readonly_no_write"] = rejected(lambda: ro.remember("a", "b", "c"))
    checks["restricted_path"] = rejected(lambda: b.remember("a", "b", "c", path="../notes"))
    checks["invalid_id"] = all(rejected(lambda: b.read(i)) for i in (None, True, -1, 2**80, "2"))
    checks["privacy"] = rejected(lambda: b.remember("x", "demo", "password=example-fixture"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda j: b.remember("batch", "批次编号", f"批次编号第{j}版"), range(8)))
    checks["concurrent_version"] = sorted(r["version"] for r in rows) == list(range(1,9))
    checks["all_revisions"] = len(b.history("batch")) == 8
    first = b.history("batch")[-1]["id"]
    def review(_):
        try:
            b.review(first, "confirm", "第一个复核")
            return 1
        except ValueError:
            return 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        checks["single_review"] = sum(pool.map(review, range(2))) == 1
    checks["review_history"] = len(b.read(first)["reviews"]) == 1
    later = b.remember("other", "跨主题", "批次修订")
    checks["wrong_topic"] = rejected(lambda: b.review(later["id"], "confirm", "不允许", first))
    checks["atomic_state"] = b.read(later["id"])["state"] == "candidate" and b.read(first)["state"] == "confirmed"
    with patch.object(retrieval, "index_revision", side_effect=ValueError("controlled fault")):
        checks["index_rollback"] = rejected(lambda: b.remember("bad", "测试", "失败回滚")) and not b.history("bad")
    for content, expected in [("limit=10\n", "match"), ("limit=60\n","changed")]:
        anchor = root / "settings.ini"
        anchor.write_text(content)
        if expected == "match":
            base = b.remember("tuning", "限速", "十次", path=anchor.name)
            b.review(base["id"], "confirm", "签收记录")
            draft = b.remember("proposed", "拟定", "十次", path=anchor.name)
        else:
            checks["cannot_confirm_changed"] = rejected(lambda: b.review(draft["id"], "confirm", "通过"))
            changes = {i["id"] for i in b.audit()["issues"] if i["status"] == "changed"}
            checks["early_warning"] = changes == {base["id"], draft["id"]}
    now = b.remember("tuning", "限速", "六十次", path=anchor.name)
    b.review(now["id"], "confirm", "新约定", base["id"])
    checks["two_way_trace"] = (b.read(base["id"])["reviews"][-1]["related_id"] == now["id"]
                               and b.read(now["id"])["reviews"][0]["related_id"] == base["id"])
    items = [{"project":project,"role":"user","text":"我们决定缓存的有效期固定为一小时。"},
             {"project":project,"role":"assistant","text":"建议把所有条目永久缓存。"},
             {"project":"other","role":"user","text":"我们决定每秒刷新。"},
             {"project":project,"role":"user","text":"不要保存这条决定，本次采用备用缓存。"}]
    def ingest():
        wire = "\n".join(json.dumps(x) for x in items)
        return json.loads(subprocess.check_output([sys.executable,"-m","kb.cli","ingest"],env=env,
                          input=wire,text=True,timeout=8))
    checks["discussions"] = ingest()["stored"] == 1 and ingest()["stored"] == 0
    checks["discussion_untrusted"] = any(r["status"] == "candidate" and r["evidence"]["type"] == "discussion"
                                         for r in b.search("缓存的有效期")["hits"])
    ref = b.remember("transport", "选择消息队列的历史依据", "只有读者离线时启用离线投递。")
    b.review(ref["id"],"confirm","合成证据演示")
    def event(prompt, **extra):
        wire = json.dumps({"prompt":prompt, "cwd":str(root)})
        t = time.monotonic()
        result = subprocess.check_output([sys.executable,"-m","kb.hook"], env={**env,**extra},
                                         input=wire, text=True,timeout=4)
        return json.loads(result), round((time.monotonic()-t)*1000,2)
    q = "选择消息队列的历史依据是什么？"
    hook, stats["hook_process_ms"] = event(q)
    context = hook.get("hookSpecificOutput", {}).get("additionalContext","")
    checks["active_recall_reference_only"] = f'read({ref["id"]})' in context and ref["body"] not in context
    checks["hook_skips"] = all(not event(t)[0] for t in ("同意","不要查历史，为什么选择消息队列？","为什么需要密码？"))
    checks["service_unavailable"] = not event(q,VFULL_PROFILE="nonexistent")[0]
    checks["disabled"] = not event(q,KB_HOOK="0")[0]
    # 在真实 PG 上分别验证成功、手工停用、框架缺失和融合异常，不能放宽过滤条件。
    args = dict(query="消息队列", mode="hybrid", limit=3)
    active = ro.search(**args)
    checks["llamaindex_active"] = (active["fusion"] == "llamaindex" and not active["fusion_fallback"]
                                   and active.get("llamaindex_version") == "0.14.26"
                                   and active["hits"][0]["id"] == ref["id"])
    with patch.dict(os.environ, KB_FUSION="postgresql"):
        pg = ro.search(**args)
        checks["manual_pg"] = pg["fusion"] == "postgresql" and pg["fusion_fallback"] is None
    with patch("kb.retrieval._fusion", side_effect=ImportError("offline")):
        missing = ro.search(**args)
        checks["missing_li"] = (missing["fusion_fallback"] == "llamaindex_unavailable"
                                and missing["hits"] == pg["hits"])
    with patch("kb.llama_fusion.QueryFusionRetriever.retrieve", side_effect=RuntimeError("offline")):
        failed = ro.search(**args)
        checks["broken_li"] = (failed["fusion"] == "postgresql" and failed["hits"] == pg["hits"]
                               and failed["fusion_fallback"] == "llamaindex_failed")
    with patch("kb.api.encoder", side_effect=OSError("offline")):
        found = b.search("消息队列")
        checks["fallback"] = found["degraded"] == "model_unavailable" and found["hits"][0]["id"] == ref["id"]
        checks["strict_mode"] = rejected(lambda: b.search("消息队列",mode="vector"))
    class BrokenModel:
        model = retrieval.HASH_MODEL + "-broken"
        def __call__(self, text):
            raise RuntimeError("synthetic model error")
    with b.db(write=True) as c:
        c.execute("UPDATE search_chunk SET model=%s WHERE project=%s", (BrokenModel.model, project))
    with patch("kb.api.encoder", return_value=BrokenModel()):
        found = b.search("消息队列")
        checks["inference_fault"] = found["degraded"] == "inference_failed" and found["hits"][0]["id"] == ref["id"]
        checks["vector_failure_explicit"] = rejected(lambda: b.search("消息队列", mode="vector"))
    with b.db(write=True) as c:
        c.execute("UPDATE search_chunk SET model='test-version' WHERE project=%s AND revision_id=%s",
                  (project,ref["id"]))
    checks["mismatch"] = b.search("消息队列")["degraded"] == "reindex_required"
    stats["rebuild"] = b.reindex()
    checks["backfill"] = b.search("消息队列", mode="hybrid")["degraded"] is None and b.read(ref["id"])["status"]=="confirmed"
    print(json.dumps(dict(ok=all(checks.values()),checks=checks,stats=stats)))
    return all(checks.values())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as place:
        sys.exit(0 if run(place) else 1)
