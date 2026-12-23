"""显式初始化单个已登记目录。预览不写库，不输出对话、文件正文或会话文件名。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from . import database, evidence, scope
from .api import discussion_topic
from .model import encoder


_EXCLUDED = {"node_modules", "vendor", "dist", "build", "target", "__pycache__", "venv"}
_CONTEXT = re.compile(
    r"# AGENTS\.md instructions|<environment_context>|<INSTRUCTIONS>|<system_reminder>|"
    r"<permissions instructions>|<developer_instructions>|<user_instructions>|"
    r"Message Type: (?:MESSAGE|FINAL_ANSWER)|<turn_aborted>|<subagent_notification>|"
    r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.IGNORECASE,
)
_MAX_LINE = 8 * 1024 * 1024


class PreviewChanged(ValueError):
    """来源或目标与用户预览时不一致，必须重新预览。"""


def source_names(source):
    """旧的 both 仍只包含普通文档和会话，归档需要明确选择。"""
    if source == "both":
        return {"markdown", "codex"}
    if source == "all":
        return {"markdown", "codex", "archive"}
    names = set(source.split(","))
    if not names <= {"markdown", "codex", "archive"}:
        raise ValueError("来源可选 markdown、codex、archive 或它们的逗号组合，也可以用 both 或 all")
    return names


def _files(base, suffixes, counts, *, roots=None, project=None, archives=False):
    """跳过依赖、构建物、链接和其他登记根。仅按需进入 .codex/project。"""
    def unreadable(_):
        """无法进入的目录计入跳过数，避免把无权限误报成完整扫描。"""
        counts["skipped"] += 1

    for folder, dirs, names in os.walk(base, onerror=unreadable):
        if roots is not None and scope.binding(roots, folder) != (project, str(base)):
            dirs.clear()
            counts["skipped"] += 1
            continue
        relative = Path(folder).relative_to(base)
        if relative.name == ".codex":
            # 不处理 .codex 本层文件，也不进入 sessions、output 或其他兄弟目录。
            dirs[:] = ["project"] if "project" in dirs else []
            continue
        allow_codex = archives and ".codex" not in relative.parts
        dirs[:] = sorted(d for d in dirs if (allow_codex and d == ".codex")
                         or (not d.startswith((".", "~")) and d.casefold() not in _EXCLUDED))
        for name in sorted(names):
            if not name.startswith((".", "~")) and name.casefold().endswith(suffixes):
                yield (relative / name).as_posix()


def _user_message(event, payload):
    """只解析两种用户消息。助手回答、工具输出和宿主注入的上下文均不采集。"""
    if payload.get("role", "user") != "user":
        return None
    if event == "event_msg" and payload.get("type") == "user_message":
        return payload.get("message")
    if (event == "response_item" and payload.get("type") == "message"
            and payload.get("role") == "user" and payload.get("channel") is None):
        parts = payload.get("content")
        if isinstance(parts, list):
            return "\n".join(p["text"] for p in parts if isinstance(p, dict)
                             and p.get("type") in ("input_text", "text") and isinstance(p.get("text"), str))
    return None


def _session(base, path, roots, target):
    """先核实首行，再逐轮核实目录。整份会话读完且归属一致后才交出候选。"""
    items = []
    # 文件名可能含完整会话 ID。只留相对文件名的指纹、事件行号与原句位置。
    file_id = sha256((base.name + "/" + path).encode()).hexdigest()[:16]
    with evidence.open_regular(base, evidence._parts(path)) as stream:
        cwd = None
        for number, line in enumerate(iter(lambda: stream.readline(_MAX_LINE + 1), b""), 1):
            if len(line) > _MAX_LINE:
                raise ValueError("会话单行过大")
            entry = json.loads(line, object_pairs_hook=scope._object)
            if not isinstance(entry, dict) or not isinstance(entry.get("payload"), dict):
                raise ValueError("会话结构异常")
            event, payload = entry.get("type"), entry["payload"]
            if number == 1:
                if event != "session_meta" or isinstance(payload.get("source"), dict):
                    raise ValueError("缺少主会话来源")
            elif event == "session_meta":
                raise ValueError("会话来源冲突")
            if event in ("session_meta", "turn_context") or "cwd" in payload:
                directory = payload.get("cwd")
                if not isinstance(directory, str) or (directory != cwd and
                        (scope.binding(roots, directory) != target or not Path(directory).is_dir())):
                    raise ValueError("会话归属不明或跨目录")
                cwd = directory
            if any(payload.get(k, target[0]) != target[0] for k in ("project", "project_id")):
                raise ValueError("项目标识不匹配")
            text = _user_message(event, payload)
            if not isinstance(text, str) or len(text) > 65536 or _CONTEXT.search(text):
                continue
            for item in evidence.extract(text):
                body = item["body"]
                proof = dict(type="discussion", origin="codex", file_id=file_id, event_line=number,
                             line=item["line"], sha256=sha256(text.encode()).hexdigest())
                items.append(dict(topic=discussion_topic(body), kind=item["kind"], body=body,
                                  title=item["title"], source=proof))
    if cwd is None:
        raise ValueError("缺少会话元数据")
    return items


def _collect(brain, roots, source, counts):
    """仅保留文档摘要和待审原句，避免将整个项目或完整对话装入内存。"""
    items = {}
    root, project = brain.root, brain.project
    selected = source_names(source)
    if selected & {"markdown", "archive"}:
        for path in _files(root, (".md", ".markdown"), counts, roots=roots, project=project,
                           archives="archive" in selected):
            origin = "archive" if ".codex" in path.split("/") else "markdown"
            if origin not in selected:
                continue
            try:
                proof, data = evidence._snapshot(root, path, None, None, roots, allow_archive=origin == "archive")
                if not data.decode("utf-8-sig").strip():
                    raise ValueError("空文档")
            except (OSError, ValueError):
                counts["skipped"] += 1
                continue
            topic = "markdown-" + sha256(f"{root}\n{path}".encode()).hexdigest()
            items[topic] = dict(topic=topic, title=path[-240:], kind="document",
                                source=dict(type="file", origin=origin, root=str(root), **proof))

    if "codex" in selected:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        for name in ("sessions", "archived_sessions"):
            base = home / name
            try:
                scope._absolute(base)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, RuntimeError):
                counts["skipped"] += 1
                continue
            for path in _files(base, (".jsonl",), counts):
                try:
                    rows = _session(base, path, roots, (project, str(root)))
                except (OSError, ValueError, RecursionError):
                    counts["skipped"] += 1
                    continue
                for row in rows:
                    if row["topic"] in items:
                        counts["duplicates"] += 1
                    else:
                        items[row["topic"]] = row
    return items


def initialize(brain, source, confirm=None):
    """按相同范围重新扫描，只有摘要匹配时才将候选和索引一起提交。"""
    with brain.db() as conn:
        roots = database.roots(conn)
    counts = dict(project=brain.project, source=source, markdown=0, archive=0, codex=0,
                  duplicates=0, skipped=0, stored=0)
    items = _collect(brain, roots, source, counts)
    # 摘要绑定项目、目录、来源和确切资料，控制台及桌面端都无需保存预览文件。
    digest = sha256(json.dumps([brain.project, str(brain.root), source]).encode())
    for key in sorted(items):
        digest.update(json.dumps(items[key], sort_keys=True).encode())
    preview = digest.hexdigest()
    if confirm is not None and confirm != preview:
        raise PreviewChanged()

    with brain.db(write=confirm is not None) as conn:
        if confirm is not None:
            # 复用项目写锁串行去重，同时防止本次导入期间出现新的子项目登记。
            conn.execute("LOCK TABLE project_root IN SHARE MODE")
            if database.roots(conn) != roots:
                raise PreviewChanged()
        # 文档仅比较同一位置的最新修订，A → B → A 仍需保留第三版。
        existing = conn.execute("""
            SELECT DISTINCT ON (topic) topic, evidence->>'sha256' AS digest
            FROM memory_revision WHERE project=%s AND topic=ANY(%s)
            ORDER BY topic, version DESC
        """, (brain.project, list(items)))
        for row in existing:
            proof = items[row["topic"]]["source"]
            if proof["type"] == "discussion" or row["digest"] == proof["sha256"]:
                counts["duplicates"] += 1
                del items[row["topic"]]

        samples = []
        for item in items.values():
            proof = item["source"]
            counts[proof["origin"]] += 1
            if proof["type"] == "file" and len(samples) < 5:
                samples.append(proof["path"])
        if confirm is None:
            return dict(counts, preview=preview, examples=samples)

        if items:
            encode = encoder()
            for item in items.values():
                proof = item["source"]
                if proof["type"] == "file":
                    current, raw = evidence._snapshot(brain.root, proof["path"], None, None, roots,
                                                      allow_archive=proof["origin"] == "archive")
                    if current["sha256"] != proof["sha256"]:
                        raise PreviewChanged()
                    item["body"] = raw.decode("utf-8-sig")
                brain._add(conn, **item, encode=encode)
                counts["stored"] += 1
    return counts
