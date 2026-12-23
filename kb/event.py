"""将受支持的客户端事件转交本机引擎。只传当前发言，不打开宿主提供的任何会话路径。"""

from hashlib import sha256
import json
from pathlib import PureWindowsPath
import re
import sys

from .client import request


def linux_directory(value, target):
    """Windows 端只认本地盘符绝对路径，拒绝网络共享、设备路径与目录回退。"""
    if not isinstance(value, str) or len(value) > 4096 or not value.isprintable():
        raise ValueError
    if target == "wsl":
        return value
    path = PureWindowsPath(value)
    if not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive) or ".." in path.parts:
        raise ValueError
    return "/".join(["/mnt", path.drive[0].lower(), *path.parts[1:]])


def fingerprint(value):
    """使用摘要关联同一轮前后事件，原始身份不进入服务和日志。"""
    if not isinstance(value, str) or not 0 < len(value) <= 512 or not value.isprintable():
        raise ValueError
    return sha256(value.encode()).hexdigest()


def forward(client, target, event):
    """由各自的输入和结束钩子提供双方可见文本，空回复结束时丢弃未配对的输入。"""
    name = event.get("hook_event_name")
    if name not in ("UserPromptSubmit", "Stop") or event.get("agent_id"):
        return {}
    start = name == "UserPromptSubmit"
    text = event.get("prompt" if start else "last_assistant_message")
    if not isinstance(text, str) or len(text.encode()) > 32768:
        text = ""
    if event.get("role", "user" if start else "assistant") != ("user" if start else "assistant"):
        text = ""
    payload = dict(client=client, target=target, cwd=linux_directory(event["cwd"], target),
                   session=fingerprint(event["session_id"]), turn=fingerprint(event.get("turn_id") or "-"),
                   name=name, text=text)
    return request("event", payload, timeout=1.6)


def main():
    """钩子故障不能阻止用户正常聊天。单次输入有大小上限，拒绝附带异常大对象的事件。"""
    try:
        raw = sys.stdin.buffer.read(1024 * 1024 + 1)
        if len(raw) <= 1024 * 1024:
            return forward(sys.argv[1], sys.argv[2], json.loads(raw))
    except Exception:
        pass
    return {}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=True))
