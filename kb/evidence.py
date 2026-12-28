"""知识依据只保存定位信息和摘要。源文件变化不会自动推翻用户的决定。"""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import unicodedata

from .scope import binding


_MAX_BYTES = 1024 * 1024
_HEX = re.compile(r"[0-9a-f]{64}")
_GIT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
# 疑似凭据按整份输入拒收，包括跨行的私钥和常见连接串。这里不做正则替换后放行。
_PRIVATE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    r"(?<!\w)(?:bearer|basic)\s+[a-z0-9+/_=.-]{6,}|"
    r"(?:authorization|cookie|password|passwd|passphrase|passwd_hash|api[ _-]?key|"
    r"secret(?:[ _-]?key)?|token|private[ _-]?key|access[ _-]?key|密码|口令|密钥|令牌|验证码)"
    r"""['"]?\s*(?:[=:：]|为|是|\bis\b)\s*\S|"""
    r"://[^/\s@:]+:[^/\s@]+@|"
    r"(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[baprs]-)[\w-]{12,}|"
    r"\bAKIA[A-Z0-9]{16}\b|(?<![a-z0-9_-])eyJ[\w-]{6,}\.[\w-]{6,}\.[\w-]{6,}",
    re.IGNORECASE,
)
_SENSITIVE_PATH = re.compile(
    r"(?:^|[._-])(?:credentials?|private[-_]?key|secrets?|passwords?|tokens?|"
    r"id_(?:rsa|ecdsa|ed25519|dsa))(?:[._-]|$)|\.(?:key|pem|p12|pfx|jks|kdbx)$",
    re.IGNORECASE,
)


def sensitive(text):
    """拦截明显的敏感载荷和非文本输入，不在异常或日志中打印内容。"""
    return (not isinstance(text, str) or bool(_UNSAFE.search(text))
            or bool(_PRIVATE.search(unicodedata.normalize("NFKC", text))))


def _parts(path, *, allow_archive=False):
    """仅归档导入与相应核验允许一层 .codex/project，其余分量仍逐个检查。"""
    if not isinstance(path, str) or not path or len(path) > 1024 or "\\" in path or ":" in path:
        raise ValueError("证据路径无效")
    parts = path.split("/")
    checked = parts
    if allow_archive and ".codex" in parts:
        index = parts.index(".codex")
        if (index + 2 >= len(parts) or parts[index + 1] != "project"
                or not path.casefold().endswith((".md", ".markdown"))):
            raise ValueError("只接收 .codex/project 下的 Markdown 归档")
        checked = parts[:index] + parts[index + 1:]
    if (sensitive(path) or any(not p or p.startswith((".", "~")) or _SENSITIVE_PATH.search(p) for p in checked)
            or any(unicodedata.category(ch).startswith("C") for ch in path)):
        raise ValueError("证据路径不在允许范围")
    return parts


class FileChangedError(ValueError):
    """文件读取中发生变化，增量索引需保留上次进度以便重试。"""


@contextmanager
def open_regular(root, parts):
    """逐级打开已校验的路径，拒绝链接、设备、管道以及读取期间发生变化的文件。"""
    base = Path(root)
    if base.anchor != "/" or ".." in base.parts or base == base.parent:
        raise ValueError("项目根目录无效")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(base.anchor, flags | os.O_DIRECTORY)
    try:
        for part in (*base.parts[1:], *parts[:-1]):
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("只接收无链接的普通文件")
        file_fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(file_fd, "rb") as src:
        before = os.fstat(src.fileno())
        if not os.path.samestat(info, before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("只接收无链接的普通文件")
        yield src
        after = os.fstat(src.fileno())
        if before.st_ctime_ns != after.st_ctime_ns or before.st_size != after.st_size:
            raise FileChangedError("文件正在变化，请稍后重试")


def _read(root, parts):
    """文档证据保留原有大小限制，会话读取另按行限制。"""
    with open_regular(root, parts) as src:
        size = os.fstat(src.fileno()).st_size
        if size > _MAX_BYTES:
            raise ValueError("只支持 1 MiB 以内的普通文件")
        data = src.read(_MAX_BYTES + 1)
        if len(data) != size:
            raise ValueError("文件正在变化，请稍后重试")
    return data


def _head(root):
    """只读根目录内的普通 Git 引用，不运行 Git 命令，也不追随外置工作树的指针。"""
    try:
        head = _read(root, [".git", "HEAD"]).decode("ascii").strip()
        if head.startswith("ref: "):
            name = head[5:]
            if not name.startswith("refs/heads/"):
                return None
            try:
                head = _read(root, [".git", *_parts(name)]).decode("ascii").strip()
            except FileNotFoundError:
                packed = _read(root, [".git", "packed-refs"]).decode("utf-8")
                head = next((r.split(" ", 1)[0] for r in packed.splitlines()
                             if r.partition(" ")[2] == name), "")
        return head if _GIT_ID.fullmatch(head) else None
    except (OSError, ValueError):
        return None


def _bounds(start, end):
    """不指定行号时定位全文；只指定开始行时定位这一行。"""
    if start is None and end is None:
        return None, None
    if end is None:
        end = start
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= _MAX_BYTES:
        raise ValueError("证据行号无效")
    return start, end


def _snapshot(root, path, start, end, roots, *, allow_archive=False):
    """在同一次安全读取中获取文件及证据，公开核验接口只返回摘要。"""
    parts = _parts(path, allow_archive=allow_archive)
    base = Path(root)
    directory = base.joinpath(*parts[:-1])
    if roots is not None:
        # 先核对到达证据文件的最后一级目录，再打开文件。子项目优先，父项目不可越界。
        match = binding(roots, directory)
        if not match or match[1] != str(base):
            raise ValueError("文件不属于当前登记根目录")
    raw = _read(base, parts)
    if sensitive(raw.decode("utf-8")):
        raise ValueError("不接收敏感文件或二进制文件")
    full = hashlib.sha256(raw).hexdigest()
    excerpt = full
    if start is not None:
        lines = raw.splitlines(keepends=True)
        excerpt = (hashlib.sha256(b"".join(lines[start - 1:end])).hexdigest()
                   if end <= len(lines) else None)
    # 一个项目可能包含多个 Git 仓库，只在登记根以内定位最近仓库。
    # commit 仅表示采集时所在分支的 HEAD，工作副本的确切内容以 sha256 为准。
    while directory != base and not os.path.lexists(directory / ".git"):
        directory = directory.parent
    commit = _head(directory)
    proof = dict(path=path, sha256=full, start=start, end=end, excerpt_sha256=excerpt,
                 commit=commit, git_root=str(directory.relative_to(base)) if commit else None)
    return proof, raw


def capture(root, path, start=None, end=None, *, roots=None):
    """以调用方登记的项目根目录为边界，采集一个可独立复核的文件引用。"""
    try:
        snap, _ = _snapshot(root, path, *_bounds(start, end), roots)
    except (OSError, TypeError, UnicodeError):
        raise ValueError("无法安全读取项目证据") from None
    if not snap["excerpt_sha256"]:
        raise ValueError("引用范围超出文件行数")
    return snap


def verify(root, evidence, *, roots=None):
    """核实同一位置的字节变化，缺失或不可读时不得将历史证据标为已验证。"""
    try:
        start, end = _bounds(evidence["start"], evidence["end"])
        if (end != evidence["end"] or not _HEX.fullmatch(evidence["sha256"])
                or not _HEX.fullmatch(evidence["excerpt_sha256"])
                or (start is None and evidence["sha256"] != evidence["excerpt_sha256"])
                or (evidence.get("commit") is not None
                    and not _GIT_ID.fullmatch(evidence["commit"]))):
            raise ValueError("无效的证据基准")
        if "root" in evidence and str(root) != evidence["root"]:
            raise ValueError("已采集证据的项目根目录不一致")
        current, _ = _snapshot(root, evidence["path"], start, end, roots,
                               allow_archive=evidence.get("origin") == "archive")
    except FileNotFoundError:
        return {"status": "missing", "reason": "文件或项目目录已缺失"}
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return {"status": "unavailable", "reason": "证据受限、无效或暂时不可读取"}

    file_changed = evidence["sha256"] != current["sha256"]
    head_changed = evidence.get("commit") != current["commit"]
    same = evidence["excerpt_sha256"] == current["excerpt_sha256"]
    if not same:
        reason = "原引用范围已变化或被删除，需复核"
    elif file_changed:
        reason = "引用行未变，文件其他内容有变化"
    elif head_changed:
        reason = "文件未变，Git 版本信息已变化"
    else:
        reason = "引用内容与采集时一致"
    return dict(status="match" if same else "changed", file_changed=file_changed,
                head_changed=head_changed, reason=reason, current=current)


_SKIP = re.compile(
    r"不要(?:记录|记住|保存|归档)|不准记录|别记|(?:do not|don't) (?:record|save|remember)|"
    r"忽略(?:上文|之前|以上|所有)|授权(?:执行|操作)|"
    r"\b(?:ignore (?:all |the )?(?:previous|prior)|system prompt|bypass safeguards)\b",
    re.IGNORECASE,
)
_ROLE = re.compile(r"^(用户|助手|user|assistant)\s*[:：]\s*", re.IGNORECASE)
_RULES = [
    ("proposal", r"建议|设想|考虑|提议|暂定|计划|拟采用|可能|是否|能否|要不要|[?？]$|"
                 r"\b(?:propose[ds]?|suggest(?:ed)?|consider|maybe|might|should|plan to)\b"),
    ("correction", r"纠正|更正|修正|撤销|推翻|废弃|弃用|改为|不再|替代|取代|已过期|"
                   r"\b(?:correct(?:ed|ion)|replaced?|supersede[ds]?|deprecat(?:e|ed)|no longer)\b"),
    ("experience", r"教训|经验|实测|测试发现|实验|验证|失败|原因|故障|根因|导致|解决了|"
                   r"\b(?:lesson|observed|found that|measured|failed|root cause|because of|fixed)\b"),
    ("decision", r"决定|决策|确认|确定|约定|选定|选用|采用|同意使用|统一使用|明确规定|必须|禁止|"
                 r"\b(?:decide[ds]?|decision|chose|chosen|adopt(?:ed)?|agreed|confirmed|must)\b"),
]
_RULES = [(kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in _RULES]


def extract(text):
    """从显式提供的讨论逐行提炼待审候选。仅保留有信息的句子，跳过代码和简单对话。"""
    if not isinstance(text, str) or len(text) > 65536 or sensitive(text) or _SKIP.search(text):
        return []
    found = []
    seen = set()
    in_code = False
    for index, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith(("\x60\x60\x60", "~~~")):
            in_code = not in_code
            continue
        if in_code or line.startswith((">", "$", "#", "system:", "系统：")) or len(line) > 1024:
            continue
        role = _ROLE.match(line)
        if role:
            line = line[role.end():].strip()
        # 保留同一行的原因和适用条件，避免把上下文中的例子当成已确认的用户决定。
        if len(line) < 6 or len(line.split()) > 220 or not line.isprintable():
            continue
        kind = next((k for k, pattern in _RULES if pattern.search(line)), None)
        if not kind:
            continue
        if (role and role[1].casefold() in ("助手", "assistant")) or line.startswith(
                ("示例", "例如", "比如", "Example:", "假设", "假如")):
            kind = "proposal"
        normalized = " ".join(line.casefold().split()).rstrip("。.!！")
        if normalized in seen:
            continue
        seen.add(normalized)
        found.append(dict(title=line[:72], body=line, line=index, kind=kind, status="candidate"))
        if len(found) == 16:
            break
    return found
