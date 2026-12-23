"""单项目交换格式。摘要校验完整性，来源负向状态随记录流转，不继承授权。"""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from .evidence import sensitive, _parts


FORMAT = "knowledge-brain/1"
_MAX = 64 * 1024 * 1024
_ABSOLUTE = re.compile(r"(?<![a-zA-Z0-9_./-])/(?![/\s*])|(?<![a-zA-Z])[a-zA-Z]:[\\/]|\\\\|~/")
_SHA = re.compile(r"[a-f0-9]{64}")
_FIELDS = {"topic": 160, "title": 240, "kind": 48, "body": 1024 * 1024}
_INACTIVE = {"rejected", "superseded", "retired"}
_STATES = {"candidate", "confirmed"} | _INACTIVE


def _line(data):
    """固定输出 UTF-8、LF 和紧凑 JSON，整体摘要覆盖头部之后的每个字节。"""
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _target(path):
    """拒绝路径回退和符号链接，不创建父目录，也不跟随现有目标。"""
    target = Path(path).absolute()
    if ".." in target.parts or target.parent.resolve(strict=True) != target.parent:
        raise ValueError
    return target


def _ref(source):
    """项目、修订 ID、主题版本及原始创建时间联合定位，避免不同独立实例的编号碰撞。"""
    return f"kb:{source['project']}:{source['id']}:v{source['version']}@{source['created_at']}"


def _proof(raw):
    """仅交换证据定位字段，剔除主机上的项目绝对路径、审核理由和会话信息。"""
    kind = raw["type"]
    if kind == "manual":
        return {"type": kind}
    if kind == "codex":
        # 本机迁移条目的正文是投影。只保留可追溯的归档引用，不传递本机路径或审阅权限。
        ref = raw["ref"]
        if (not isinstance(ref, str) or sensitive(ref)
                or not re.fullmatch(r"document:[1-9]\d*(?:#[1-9]\d*)?|workflow:[\w.-]{1,160}:[1-9]\d*", ref)):
            raise ValueError
        return {"type": kind, "ref": ref}
    digest = raw["sha256"]
    if not _SHA.fullmatch(digest):
        raise ValueError
    if kind == "discussion" and type(raw["line"]) is int and raw["line"] > 0:
        return {"type": kind, "line": raw["line"], "sha256": digest}
    if kind != "file":
        raise ValueError
    # 这里只校验交换文件中的相对定位，不根据外部记录打开本机文件。
    _parts(raw["path"], allow_archive=True)
    start, end, commit = raw["start"], raw["end"], raw.get("commit")
    if start is not None or end is not None:
        if type(start) is not int or type(end) is not int or not 1 <= start <= end:
            raise ValueError
    elif raw["excerpt_sha256"] != digest:
        raise ValueError
    if not _SHA.fullmatch(raw["excerpt_sha256"]):
        raise ValueError
    if commit is not None and not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit):
        raise ValueError
    return dict(type=kind, path=raw["path"], sha256=digest, excerpt_sha256=raw["excerpt_sha256"],
                start=start, end=end, commit=commit)


def _validate(project, item):
    """导入与导出共用白名单。附加字段、绝对路径、异常摘要及跨项目记录一律拒绝。"""
    if set(item) != set(_FIELDS) | {"source"}:
        raise ValueError
    for key, limit in _FIELDS.items():
        value = item[key]
        if (not isinstance(value, str) or not value.strip() or len(value) > limit
                or sensitive(value) or _ABSOLUTE.search(value)):
            raise ValueError
    source = item["source"]
    if set(source) != {"type", "project", "id", "version", "state", "created_at", "proof", "sha256", "ref"}:
        raise ValueError
    if (source["type"] != "import" or source["project"] != project or source["state"] not in _STATES
            or type(source["id"]) is not int or not 0 < source["id"] < 2**63
            or type(source["version"]) is not int or not 0 < source["version"] < 2**31
            or len(source["created_at"]) > 40 or datetime.fromisoformat(source["created_at"]).tzinfo is None
            or source["ref"] != _ref(source) or source["sha256"] != sha256(item["body"].encode()).hexdigest()
            or source["proof"] != _proof(source["proof"])):
        raise ValueError


def _record(row, project):
    """保留来源身份，只允许本地复核收紧可用范围，不能把候选或历史记录升为已确认。"""
    if row["project"] != project or row["state"] not in _STATES | {"archived"}:
        raise ValueError
    source = row["evidence"]
    if source["type"] != "import":
        # 来源退役不能被本地待审状态覆盖。带快照的文件投影同样只交换摘要与修订号。
        state = source.get("state") if source.get("state") in _INACTIVE else row["state"]
        # 交换格式沿用旧协议，接收端不继承本机的自动归档资格。
        if state == "archived":
            state = "candidate"
        proof = {"type": "codex", "ref": source["ref"]} if source.get("snapshot") else source
        source = dict(type="import", project=project, id=row["id"], version=row["version"],
                      state=state, created_at=row["created_at"].astimezone(timezone.utc).isoformat(),
                      proof=_proof(proof), sha256=sha256(row["body"].encode()).hexdigest())
        source["ref"] = _ref(source)
    elif source["state"] in ("candidate", "confirmed") and row["state"] in _INACTIVE:
        # 只改导出副本。来源已退役或被替代时，保留原始原因，避免被中转实例的隔离状态覆盖。
        source = dict(source, state=row["state"])
    item = {key: row[key] for key in _FIELDS}
    item["source"] = source
    _validate(project, item)
    return item


def export_file(brain, path):
    """只读导出当前项目；全部行通过校验后才以独占方式创建权限 0600 的文件。"""
    try:
        target = _target(path)
        project = brain.project
        payload = bytearray()
        count = skipped = 0
        with brain.db() as conn, conn.cursor(name="portable") as rows:
            rows.execute("""
                SELECT id,project,title,topic,body,kind,state,version,created_at,evidence
                FROM memory_revision WHERE project=%s ORDER BY id
            """, (project,))
            for row in rows:
                # 自动投影和本地初始化记录可能包含本机路径。整条排除并报告，禁止改写正文。
                # 原生手工记录及其他校验失败仍按原规则拒绝整个导出。
                source = row["evidence"]
                automatic = source.get("snapshot") or source.get("origin") in ("markdown", "archive", "codex", "automatic")
                if automatic and any(_ABSOLUTE.search(row[k]) for k in _FIELDS):
                    skipped += 1
                    continue
                payload.extend(_line(_record(row, project)))
                count += 1
                if len(payload) > _MAX:
                    raise ValueError
        if skipped and not count:
            raise ValueError("没有可安全导出的记录")
        digest = sha256(payload).hexdigest()
        header = _line(dict(format=FORMAT, project=project, count=count, sha256=digest))
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as dest:
            dest.write(header)
            dest.write(payload)
        return {"project": project, "exported": count, "sha256": digest,
                "complete": not skipped, "skipped_restricted": skipped}
    except FileExistsError:
        raise ValueError("导出目标已存在，拒绝覆盖") from None
    except Exception:
        raise ValueError("导出失败，请检查文件、范围、大小和敏感内容") from None


def _validated_records(path, project):
    """先校验完整文件，再允许第一条候选写入，避免截断或跨项目文件产生部分污染。"""
    fd = os.open(_target(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX + 1024:
            raise ValueError
        header = json.loads(src.readline(1025))
        payload = src.read(_MAX + 1)
        if os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
            raise ValueError
    if (set(header) != {"format", "project", "count", "sha256"} or header["format"] != FORMAT
            or header["project"] != project or len(payload) > _MAX or type(header["count"]) is not int
            or payload.count(b"\n") != header["count"] or sha256(payload).hexdigest() != header["sha256"]):
        raise ValueError
    items = []
    for line in payload.splitlines():
        item = json.loads(line)
        _validate(project, item)
        items.append(item)
    if len(items) != header["count"]:
        raise ValueError
    return items


def import_file(brain, path):
    """交给导入入口按来源处理候选和负向状态。写入中断后可使用原文件重试。"""
    try:
        items = _validated_records(path, brain.project)
        count = updated = 0
        for item in items:
            result = brain.import_record(**item)
            if result is not None:
                if result.get("source_updated") is True:
                    updated += 1
                else:
                    count += 1
        receipt = {"project": brain.project, "imported": count, "skipped": len(items) - count - updated}
        if updated:
            receipt["updated"] = updated
        return receipt
    except Exception:
        raise ValueError("导入失败，请检查项目、记录校验和来源冲突。已写入的候选可幂等重试。") from None
