"""由宿主单独选择的用户发言采集入口。仅提交值得复核的讨论，绝不自动确认。"""
import json
import os
import signal
import sys

from .client import request
from .evidence import extract
from .hook import _scope, _timeout, capture_declined, declined


def receive(event):
    """先检查来源、显式开关、真实目录和敏感信息。不会遍历已有聊天记录。"""
    if (os.getenv("KB_LEARN") != "1" or not isinstance(event, dict)
            or event.get("hook_event_name") != "UserPromptSubmit" or event.get("role","user") != "user"):
        return
    text = event.get("prompt")
    if (not isinstance(text, str) or len(text) > 4096 or capture_declined(text)
            or declined(text) or not extract(text)):
        return
    cwd = event.get("cwd")
    match = _scope(cwd)
    if not match:
        return
    project, root = match
    if any(event.get(k, project) != project for k in ("project", "project_id")):
        return
    request("learn", {"project":project, "root":root, "cwd":cwd, "prompt":text}, timeout=1.3)


def main():
    """超时或服务不可用均放行原发言，采集结果在控制台中检查。"""
    signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, 1.4)
    try:
        if os.getenv("KB_LEARN") == "1":
            raw = sys.stdin.buffer.read(65537)
            if len(raw) <= 65536:
                receive(json.loads(raw))
    except Exception:
        pass
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print("{}")


if __name__ == "__main__":
    main()
