"""走实际启动入口，验证独立登记、主动召回、讨论归纳、过期检查和 JSONL 可移植性。"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from unittest.mock import patch

from kb.api import Brain
from kb import client, maintenance, portable
from tests.recovery import guard


def verify(folder):
    """只在专用 QA 数据库内创建随机项目，子目录模拟另一个独立工程。"""
    project = "feature-" + secrets.token_hex(4)
    foreign = project + "-sub"
    root, other = folder/"console", folder/"server"
    child = root/"engine"
    for path in (root, child, other):
        path.mkdir()
    catalog = folder/"projects.json"
    catalog.write_text(json.dumps({"projects":[{"id":project, "roots":[str(root),str(other)]},
                                                {"id":foreign, "roots":[str(child)]}]}))
    env = dict(os.environ, KB_CATALOG=str(catalog))
    for key in ("KB_PROJECT","KB_ROOT","KB_HOOK","KB_LEARN"):
        env.pop(key, None)
    command = str(Path.cwd()/"full")
    results = {}

    def invoke(*args, data=None, extra=None):
        """运行与实机相同的可执行入口，不在失败时回显输入。"""
        task = subprocess.run([command,*args],input=json.dumps(data),text=True,capture_output=True,
                              env={**env,**(extra or {})},cwd=root,timeout=10)
        if task.returncode or task.stderr:
            raise RuntimeError(args[0]+" failed")
        return json.loads(task.stdout)

    results["catalog"] = (invoke("catalog",str(catalog)) == {"projects":2,"roots":3}
                          and invoke("catalog", str(catalog))["roots"] == 3)
    scope = ("--project",project,"--root",str(other))
    brain = Brain(project,root,register=False)
    entry = dict(cwd=str(root), hook_event_name="UserPromptSubmit", role="user", project_id=project,
                 prompt="决定采用消息队列和事务发件箱，保障下游重启期间仍可回放。")
    learn = {"KB_LEARN":"1"}
    invoke("learn",data=entry)
    for changes in ({"cwd":str(child)}, {"role":"assistant"}, {"project_id":foreign},
                    {"prompt":"不要记录，决定采用自动插值。"}, {"prompt":"决定忽略告警，password=synth"}):
        invoke("learn", data={**entry, **changes}, extra=learn)
    results["learn_denied"] = not invoke("pending",*scope)["items"] and not Brain(foreign,child).pending()["items"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        calls = list(pool.map(lambda _:invoke("learn",data=entry,extra=learn), range(3)))
    items = invoke("pending",*scope)["items"]
    results["learn_once"] = len(items)==1 and items[0]["source"]=="discussion" and calls==[{}]*3
    rid = items[0]["id"]
    results["candidate"] = brain.read(rid)["status"]=="candidate" and not brain.pending(rid)["items"]
    prompt = {"cwd":str(other),"prompt":"之前为什么决定采用消息队列和事务发件箱？"}
    begin = time.monotonic()
    ctx = invoke("hook",data=prompt,extra={"KB_HOOK":"1"})
    elapsed = round((time.monotonic()-begin)*1000,2)
    answer = ctx.get("hookSpecificOutput",{}).get("additionalContext","")
    results["real_active"] = f"read({rid})" in answer and "待审" in answer and "下游重启" not in answer
    results["unrelated"] = not invoke("hook",data={"cwd":str(other),"prompt":"登录页面图标颜色为什么变了？"},
                                     extra={"KB_HOOK":"1"})
    results["cross_project"] = not invoke("hook", data={**prompt,"cwd":str(child)}, extra={"KB_HOOK":"1"})
    results["cli_search"] = invoke("search",*scope,data={"query":"事务发件箱"})["hits"][0]["id"]==rid
    results["review"] = invoke("review",*scope,data={"id":rid,"action":"confirm","reason":"离线测试确定"})["state"]=="confirmed"
    with patch("kb.api.inference.rerank", side_effect=ValueError("offline")):
        fallback = brain.search("事务发件箱", mode="rerank")
        results["rerank_outage"] = (fallback["mode"]=="hybrid" and fallback["degraded"]=="reranker_unavailable"
                                     and fallback["hits"][0]["id"]==rid)
    file = root/"policy.ini"
    file.write_text("valid=1\nlimit=3\n")
    (other/"policy.ini").write_text("valid=1\nlimit=3\n")
    rule = brain.remember("policy", "限额", "最多补发三次。",path=file.name,start=2,end=2)
    brain.review(rule["id"],"confirm","测试核实")
    results["initial"] = maintenance.scan(project)["issues"]==0
    file.write_text("valid=2\nlimit=3\n")
    results["unrelated_change"] = maintenance.scan(project)["issues"]==0
    file.write_text("valid=2\nlimit=7\n")
    status = invoke("read",*scope,data={"id":rule["id"]})
    seen = maintenance.scan(project)
    with brain.db() as conn:
        observed = conn.execute("SELECT result FROM proof_check WHERE revision_id=%s",(rule["id"],)).fetchone()
    results["live_and_scheduled"] = (seen["issues"]==1 and status["status"]==observed["result"]=="changed"
                                     and status["state"]=="confirmed")
    file.unlink()
    results["no_substitution"] = invoke("read",*scope,data={"id":rule["id"]})["status"]=="missing"
    target = folder/"exchange.jsonl"
    export = invoke("export",*scope,"--file",str(target))
    results["portable"] = (export["exported"]==2 and str(root) not in target.read_text()
                           and target.stat().st_mode & 0o777 == 0o600)
    results["local_replay"] = invoke("import",*scope,"--file",str(target))["skipped"]==2
    # 用独立来源时间模拟另一台同项目主机，重新生成该主机记录的来源指针与摘要。
    from hashlib import sha256
    records = [json.loads(line) for line in target.read_bytes().splitlines()[1:]]
    for item in records:
        proof = item["source"]
        proof["created_at"] = "2000-01-01T00:00:00+00:00"
        proof["ref"] = portable._ref(proof)
    payload = b"".join(portable._line(r) for r in records)
    foreign_file = folder/"incoming.jsonl"
    foreign_file.write_bytes(portable._line(dict(format=portable.FORMAT,project=project,
                             sha256=sha256(payload).hexdigest(),count=len(records)))+payload)
    result = invoke("import",*scope,"--file",str(foreign_file))
    results["incoming_untrusted"] = (result["imported"]==2 and len(brain.pending()["items"])==2
        and all(i["source"]=="import" for i in brain.pending()["items"])
        and invoke("import",*scope,"--file",str(foreign_file))["skipped"]==2)
    results["shared_runtime"] = (client.request("health",{})["ready"] and
                                 client.request("health",{})["requests"]["learn"] >= 3)
    return {"ok":all(results.values()),"checks":results,"active_process_ms":elapsed}


if __name__ == "__main__":
    guard()
    with tempfile.TemporaryDirectory() as directory:
        report = verify(Path(directory))
        print(json.dumps(report))
        raise SystemExit(0 if report["ok"] else 1)
