"""使用独立 Codex 进程在无网、无账号环境验证 MCP 客户端。无模型调用。"""
import json
import os
from pathlib import Path
import select
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import psycopg

from kb.api import Brain
from tests.recovery import guard, verify_connection, SOURCE

BASE = Path.cwd()
CODEX = Path.home() / ".codex/packages/standalone/current/bin/codex"


def run():
    """沙箱只准 Unix socket，临时 HOME 不读取现有配置。"""
    try:
        sock = socket.socket(socket.AF_INET)
    except OSError:
        pass
    else:
        sock.close()
        raise RuntimeError("需要在禁网单元内运行")
    guard()
    with psycopg.connect("", dbname=SOURCE) as db:
        verify_connection(db, SOURCE)
    if not CODEX.is_absolute() or not CODEX.is_file():
        raise RuntimeError("独立 Codex 未安装")
    with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as td:
        home = Path(td)
        root = home / "workspace"
        root.mkdir()
        project = "client-" + secrets.token_hex(4)
        b = Brain(project, root)
        row = b.remember("transport", "消息队列的历史依据", "曾因接收端短时离线，决定启用延迟投递。")
        rid = row["id"]
        b.review(rid, "confirm", "本地合成演示")
        # 客户端进程只传递此实验所需的公开参数，无任何既有登录信息。
        env = {k: os.environ[k] for k in ("PATH", "TMPDIR", "LC_ALL", "LD_LIBRARY_PATH")}
        env.update(HOME=td, CODEX_HOME=td, TMPDIR=td, RUST_LOG="error", VFULL_PROFILE="qa")
        version = subprocess.check_output([CODEX, "--version"], cwd=root, env=env,
                                          timeout=10, text=True, stderr=subprocess.DEVNULL).strip()
        scope = {k: os.environ[k] for k in (
            "VFULL_PROFILE", "VF_DIR", "VF_RUN", "VF_STATE", "LD_LIBRARY_PATH", "LC_ALL")}
        scope.update(HOME=td, TMPDIR=td, CODEX_HOME=td, KB_PROJECT=project, KB_ROOT=str(root), PYTHONDONTWRITEBYTECODE="1")
        props = ["[analytics]", "enabled = false", "[mcp_servers.brain]",
                 "command = " + json.dumps(sys.executable), 'args = ["-B","-m","kb.mcp"]',
                 "cwd = " + json.dumps(str(BASE)), "startup_timeout_sec = 15",
                 "[mcp_servers.brain.env]"]
        props.extend(f"{k} = {json.dumps(v)}" for k, v in scope.items())
        (home / "config.toml").write_text("\n".join(props) + "\n")
        proc = subprocess.Popen([CODEX, "app-server", "--listen", "stdio://"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                bufsize=0, cwd=root, env=env)
        # 无缓冲读避免通知和请求响应恰好合并成一包时丢失响应。
        buffer = bytearray()
        def rpc(idx, method, params):
            message = dict(method=method, params=params)
            if idx is not None:
                message["id"] = idx
            proc.stdin.write((json.dumps(message) + "\n").encode())
            if idx is None:
                return
            end = time.monotonic() + 35
            while time.monotonic() < end:
                if b"\n" not in buffer:
                    if not select.select([proc.stdout], [], [], 1)[0]:
                        continue
                    data = os.read(proc.stdout.fileno(), 65536)
                    if not data:
                        raise RuntimeError(method + " 客户端退出")
                    buffer.extend(data)
                    continue
                line, _, rest = buffer.partition(b"\n")
                buffer[:] = rest
                obj = json.loads(line)
                if obj.get("id") != idx:
                    continue
                if obj.get("error"):
                    raise RuntimeError(f"{method} error {obj['error']['code']}")
                return obj["result"]
            raise TimeoutError(method)

        try:
            rpc(1, "initialize", {"clientInfo": {"name": "brain_lab", "title": "Brain","version": "4.1.0"},
                                  "capabilities": {"experimentalApi": True}})
            rpc(None, "initialized", {})
            status = rpc(2, "mcpServerStatus/list", {"serverName":"brain", "detail":"full"})
            tools = sorted(next(t["tools"] for t in status["data"] if t["name"] == "brain"))
            assert tools == ["chat_read", "chat_search", "history", "read", "search"], tools
            info = rpc(3, "thread/start", {"ephemeral": True, "cwd": str(root), "sandbox":"read-only"})
            thread = info["thread"]["id"]
            def invoke(idx, name, args):
                return rpc(idx, "mcpServer/tool/call", {"threadId":thread,"server":"brain",
                                                          "tool":name,"arguments":args})
            result = invoke(4, "search", {"query": "消息队列", "limit": 3})
            assert not result.get("isError")
            obj = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            assert obj["hits"][0]["id"] == rid and obj["hits"][0]["status"] == "confirmed"
            reply = invoke(5, "read", {"id": rid})
            assert json.loads(reply["content"][0]["text"])["body"] == row["body"]
            # 新项目未启用夜间索引，真实客户端也不能把工程知识当作聊天取回。
            chats = invoke(6, "chat_search", {"query": "消息队列"})
            assert json.loads(chats["content"][0]["text"])["hits"] == []
            missing = invoke(7, "chat_read", {"reference": "chat:user:" + "0" * 64})
            assert json.loads(missing["content"][0]["text"])["status"] == "UNAVAILABLE"
            print(json.dumps({"client": version, "tools": tools,
                              "encoder":obj.get("encoder", obj.get("model")), "found":True, "read":True,
                              "offline":True, "login":False, "model_turns":0}))
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=8)
            proc.stdout.close()


if __name__ == "__main__":
    run()
