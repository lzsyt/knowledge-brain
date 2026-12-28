"""本地 Codex 主会话的只读解析。夜间索引和按引用核对始终走同一条路径。"""

from datetime import datetime
from hashlib import sha256
from itertools import chain
import json
import os
import re

from . import evidence, hook, scope
from .conversation import _safe
from .initialize import _files


BLOCK = 2 * 1024 * 1024
QUOTES = re.compile(rb'(?<!\\)(?:\\\\)*"')
ATTACHMENT = re.compile(rb'"(?:image_url|image|output|arguments)"\s*:\s*$')


def files(base):
    """只枚举用户启用的会话目录。数据库只看到相对文件名的摘要。"""
    root = scope._absolute(base)
    if root.name != "sessions" or not root.is_dir() or root.stat().st_uid != os.getuid():
        raise ValueError("会话目录不可用")
    counts = {"skipped": 0}
    for name in _files(root, (".jsonl",), counts):
        yield sha256(name.encode()).hexdigest(), name
    if counts["skipped"]:
        raise OSError("部分会话目录暂时不可读")


def _compact_line(stream, block):
    """分块跳过大附件和工具输出，保留完整事件结构，避免拼接整张图片。"""
    out = bytearray()
    opened = None
    omit = False
    carry = b""
    while block:
        # 跨块的一对转义符不能被误判为未转义引号。只将奇数个尾随反斜杠中的最后一个移到下一块。
        block = carry + block
        carry = b""
        if (len(block) - len(block.rstrip(b"\\"))) % 2:
            block, carry = block[:-1], b"\\"
        start = 0
        for end in chain((m.end() - 1 for m in QUOTES.finditer(block)), [len(block)]):
            # 单个可见文本限制为 32 KiB，转义后也不超过 1 MiB。超长值置空，不截断后误认成指令。
            if opened is not None and not omit and len(out) - opened + end - start > BLOCK // 2:
                del out[opened:]
                out.extend(b"null")
                omit = True
            if not omit:
                out.extend(block[start:end])
            if len(out) > BLOCK:
                # 过大的非附件结构无法验证，消费完整行并中断当前问答。
                while block and not block.endswith(b"\n"):
                    block = stream.readline(BLOCK)
                if not block:
                    return None
                return {}
            if end == len(block):
                break
            if opened is None:
                opened = len(out)
                omit = bool(ATTACHMENT.search(out[-64:]))
                out.extend(b"null" if omit else b'"')
            else:
                if not omit:
                    out.extend(b'"')
                opened, omit = None, False
            start = end + 1
        if block.endswith(b"\n"):
            return out
        block = stream.readline(BLOCK)
    return None


def next_event(stream):
    """采集和回读共用同一行边界。未写完的末行回退，完整坏行交由消费端清理待答状态。"""
    start = stream.tell()
    line = stream.readline(BLOCK)
    if not line.endswith(b"\n"):
        line = _compact_line(stream, line) if len(line) == BLOCK else None
        if line is None:
            stream.seek(start)
            return None
        if isinstance(line, dict):
            return line
    try:
        event = json.loads(line, object_pairs_hook=scope._object)
        return event if isinstance(event, dict) else {}
    except (ValueError, RecursionError):
        return {}


def timestamp(value):
    """只接受有时区的发言时间，不使用文件修改时间代替。"""
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is not None:
                return stamp
        except ValueError:
            pass
    return None


def _visible(payload):
    """仅收可见文本。拒绝存档、宿主上下文或敏感内容使整轮不参与索引。"""
    parts = payload.get("content")
    if not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
        return None
    chunks = [p.get("text") for p in parts if p.get("type") in ("input_text", "output_text", "text")]
    if not chunks or not all(isinstance(t, str) for t in chunks):
        return None
    text = "\n".join(chunks)
    if not evidence.sensitive(text) and _safe(text) and not hook.declined(text):
        return text
    return None


def _pairs(stream, target, cwd):
    """新问题先清空待答状态。跨目录、中断、坏行或新的轮次均不能继承上一轮问题。"""
    pending = None
    active = True
    turn = None
    while True:
        pos = stream.tell()
        event = next_event(stream)
        if event is None:
            return
        kind, payload = event.get("type"), event.get("payload")
        if kind == "session_meta":
            return
        if not isinstance(payload, dict) or not isinstance(kind, str):
            pending = None
            continue
        if any(payload.get(k, target[0]) != target[0] for k in ("project", "project_id")):
            return
        if kind == "turn_context":
            tid = payload.get("turn_id")
            active = payload.get("cwd") == cwd
            if not active or tid != turn:
                pending = None
            turn = tid
            continue
        if payload.get("cwd", cwd) != cwd:
            active = False
            pending = None
        if kind == "event_msg" and payload.get("type") in (
                "turn_aborted", "task_started", "task_complete", "turn_started", "turn_complete"):
            pending = None
            continue
        if kind != "response_item" or payload.get("type") != "message" or not active:
            continue
        if payload.get("turn_id", turn) != turn or payload.get("agent_id"):
            pending = None
            continue
        role = payload.get("role")
        stamp = timestamp(event.get("timestamp"))
        if role == "user":
            pending = None
            if stamp and payload.get("channel") in (None, "final"):
                text = _visible(payload)
                if text:
                    pending = pos, stamp, text
        elif role == "assistant" and pending and payload.get("phase") in (None, "final_answer", "final"):
            if payload.get("channel") not in (None, "final"):
                continue
            question, pending = pending, None
            text = _visible(payload)
            if stamp and stamp >= question[1] and text:
                yield question, (pos, stamp, text)


def turns(base, name, roots, target, *, since=None, cutoff=None, position=None):
    """校验文件身份及目录现行归属。按位置回读时也复核从文件头到原问答的完整配对。"""
    with evidence.open_regular(base, evidence._parts(name)) as stream:
        st = os.fstat(stream.fileno())
        if st.st_uid != os.getuid() or (since and st.st_mtime < since.timestamp()):
            return
        header = next_event(stream)
        if not header or header.get("type") != "session_meta":
            return
        meta = header.get("payload")
        if not isinstance(meta, dict) or isinstance(meta.get("source"), dict):
            return
        if any(meta.get(k) for k in ("agent_id", "agent_role", "forked_from_id")):
            return
        if any(meta.get(k, target[0]) != target[0] for k in ("project", "project_id")):
            return
        sid, cwd = meta.get("id"), meta.get("cwd")
        if not isinstance(sid, str) or not sid or not isinstance(cwd, str):
            return
        if hook.automatic_binding(roots, cwd) != target:
            return
        session = sha256(sid.encode()).hexdigest()
        for question, answer in _pairs(stream, target, cwd):
            if cutoff and answer[1] >= cutoff:
                continue
            if since and answer[1] < since:
                continue
            if position is not None and question[0] != position:
                if question[0] > position:
                    return
                continue
            yield session, question, answer
            if position is not None:
                return


def digest(root, key, session, question, answer):
    """引用绑定整轮、目录和匿名会话。任一发言或位置有变动都不能用旧引用读新内容。"""
    material = [root, key, session]
    for pos, stamp, text in (question, answer):
        material.extend((str(pos), stamp.isoformat(), text))
    return sha256("\0".join(material).encode()).hexdigest()
