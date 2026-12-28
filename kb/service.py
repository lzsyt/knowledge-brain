"""一个常驻进程服务多个独立 Codex 会话，按请求绑定项目，线程共享已预热模型。"""
from collections import Counter
import json
import os
from pathlib import Path
import signal
import socket
import socketserver
import stat
import struct
import threading
from time import monotonic

from .api import Brain
from .client import endpoint
from . import database, hook, maintenance, model, retrieval

METRICS = Counter()
MUTEX = threading.Lock()
BOOT = monotonic()
READY = {}
# 主动提示只有很短的客户端等待时间。限制耗时的精排，不让同批输入排队等精排。
_RECALL_RANKERS = threading.BoundedSemaphore(2)


def _recall(brain, prompt):
    """两个自动请求可同时走精排，其他请求沿用混合初排，结果不缓存也不跨请求传递。"""
    if not _RECALL_RANKERS.acquire(blocking=False):
        with MUTEX:
            METRICS["recall_skip_rerank"] += 1
        return brain.recall(prompt, rerank=False)
    try:
        return brain.recall(prompt)
    finally:
        _RECALL_RANKERS.release()


def dispatch(op, data):
    """只有独立采集入口可提出候选。MCP 只暴露只读方法，任何入口都不能在此注册或审核。"""
    if op == "health":
        with database.connect() as conn:
            version = conn.execute("""
                SELECT extversion FROM pg_extension WHERE extname='vector'
            """).fetchone()["extversion"]
            totals = conn.execute("""
                SELECT (SELECT count(*) FROM kb_project) AS projects,
                       (SELECT count(*) FROM project_root) AS roots,
                       count(*) AS revisions, count(*) FILTER (WHERE state='candidate') AS pending
                  FROM memory_revision
            """).fetchone()
        with MUTEX:
            return dict(READY, counts=totals, version="4.2.1", profile=database.PROFILE, pgvector=version,
                        uptime_s=round(monotonic()-BOOT), requests=dict(METRICS), maintenance=maintenance.snapshot())
    if op == "event":
        from .conversation import receive
        return receive(data)
    if op not in ("search", "read", "history", "recall", "learn", "chat_search", "chat_read"):
        raise ValueError
    # 本地套接字也接受自动提示请求，明确拒绝的输入不应进入数据库或模型。
    if op == "recall" and hook.declined(data["prompt"]):
        return []
    project, root = data["project"], data["root"]
    if not Path(root).is_absolute():
        raise ValueError
    brain = Brain(project, root, readonly=True)
    if op in ("recall","learn"):
        with brain.db() as conn:
            if hook.automatic_binding(database.roots(conn), data["cwd"]) != (project, root):
                raise ValueError
        if op == "learn":
            if not isinstance(data["prompt"], str) or len(data["prompt"]) > 4096:
                raise ValueError
            writer = Brain(project,root,register=False)
            return {"stored":len(writer.capture(data["prompt"], cwd=data["cwd"]))}
        return _recall(brain, data["prompt"])
    args = data["arguments"]
    if op in ("chat_search", "chat_read"):
        from . import chat_search
        method = chat_search.search if op == "chat_search" else chat_search.read
        return method(brain, **args)
    if op == "search":
        return brain.search(**args)
    if op == "history":
        return {"revisions": brain.history(**args)}
    return brain.read(**args)


class Handler(socketserver.StreamRequestHandler):
    """只接受同一系统用户，失败时不返回内部栈或任何原始参数。"""
    def handle(self):
        start = monotonic()
        self.request.settimeout(5)
        try:
            _, uid, _ = struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                raise ValueError
            frame = self.rfile.readline(131073)
            if len(frame)>131072 or not frame.endswith(b"\n"):
                raise ValueError
            message = json.loads(frame)
            op = message["op"]
            result = dispatch(op, message["data"])
            response = {"ok":True, "result":result}
            label = op
            if op == "search" and (result.get("degraded") or result.get("fusion_fallback")):
                label = "degraded"
        except Exception:
            response = {"ok":False}
            label = "denied_or_unavailable"
        with MUTEX:
            METRICS[label] += 1
            if monotonic()-start > 1:
                METRICS["over_one_second"] += 1
        try:
            self.wfile.write(json.dumps(response,ensure_ascii=False,allow_nan=False).encode()+b"\n")
        except (OSError, UnicodeError, ValueError):
            return


class LocalServer(socketserver.ThreadingUnixStreamServer):
    """最多处理八个并发请求，保留数据库连接余量给提炼、备份和控制台。"""
    request_queue_size = 32
    daemon_threads = True
    slots = threading.BoundedSemaphore(8)

    def process_request(self, request, client_address):
        if self.slots.acquire(timeout=0.5):
            super().process_request(request,client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request,client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        with MUTEX:
            METRICS["request_error"] += 1


def main():
    """初始化一次；模型异常仍提供显式降级的只读检索。"""
    path = endpoint()
    if path.exists():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise ValueError
        with socket.socket(socket.AF_UNIX) as sock:
            try:
                sock.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise RuntimeError("实例已运行")
    try:
        READY.update(model.warmup())
    except Exception:
        READY.update(ready=False, error="model_warmup_failed")
    READY.update(retrieval.fusion_status())
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with LocalServer(str(path), Handler) as server:
        from .conversation import run
        threading.Thread(target=run, args=(stop,), daemon=True, name="conversation").start()
        threading.Thread(target=maintenance.run, args=(stop,), daemon=True, name="maintenance").start()
        server.timeout = 0.4
        try:
            while not stop.is_set():
                server.handle_request()
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
