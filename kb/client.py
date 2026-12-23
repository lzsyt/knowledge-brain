"""无模型依赖的本地客户端，MCP 和输入钩子都复用用户私有套接字。"""
import json
import os
from pathlib import Path
import socket
import stat
import sys


def endpoint():
    """区分研发、日常数据目录，禁止套接字重定向。"""
    profile = os.getenv("VFULL_PROFILE", "main")
    if profile not in ("main", "qa"):
        raise ValueError("未知实例")
    root = Path(__file__).resolve().parents[1] / "run" / profile
    attrs = root.stat()
    if (root.resolve() != root or attrs.st_uid != os.getuid() or attrs.st_mode & 0o077):
        raise ValueError("运行目录必须当前用户独占")
    return root / "brain.sock"


def request(op, payload, timeout=20):
    """一问一答连接，不通过 IP 发送问题，不记录输入。"""
    path = endpoint()
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError("私有服务不可用")
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(timeout)
        sock.connect(str(path))
        sock.sendall(json.dumps({"op":op, "data":payload},ensure_ascii=False).encode() + b"\n")
        with sock.makefile("rb") as f:
            packet = json.loads(f.readline(4*1024*1024))
    if not packet.get("ok"):
        raise ValueError("请求被拒绝或依据不可用")
    return packet["result"]


if __name__ == "__main__":
    try:
        print(json.dumps(request("health", {}, 2), ensure_ascii=False))
    except (ValueError, OSError):
        sys.exit("VFull 当前未运行或正在启动")
