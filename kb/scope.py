"""项目归属只取自显式传入的登记，不搜索用户目录，也不猜测默认项目。"""

import json
import os
from pathlib import Path
import re
import stat


_PROJECT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
_MAX_CATALOG = 1024 * 1024


def _path(value):
    """仅接受 Linux 或 WSL 绝对路径，禁止根目录、回退分量和控制字符。"""
    path = Path(value)
    if (path.anchor != "/" or path == path.parent or ".." in path.parts
            or not str(path).isprintable()):
        raise ValueError("需要明确的绝对路径")
    return path


def _absolute(value):
    """候选路径需实际存在，防止通过链接借用其他项目的身份。"""
    path = _path(value)
    if path.resolve(strict=True) != path:
        raise ValueError("项目路径不允许经过符号链接")
    return path


def _index(roots, current=None):
    """按设备与目录标识登记，避免 WSL 盘符下的大小写别名导致父项目误认子项目。"""
    if not isinstance(roots, dict) or not roots:
        raise ValueError("缺少项目登记")
    # 只匹配一个 cwd 时不访问无关挂载。先按目录分量筛选，再核对实际目录身份。
    # 使用 casefold 仅为了包含 Windows 上可能的别名，不能单凭字符串授权。
    candidates = ({str(p).casefold() for p in (current, *current.parents)}
                  if current is not None else None)
    directories = {}
    for project, paths in roots.items():
        if (not isinstance(project, str) or not _PROJECT.fullmatch(project)
                or not isinstance(paths, list) or not paths):
            raise ValueError("项目标识或根目录无效")
        for value in paths:
            if candidates is not None and str(_path(value)).casefold() not in candidates:
                continue
            root = _absolute(value)
            info = root.stat(follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("项目根目录不可用")
            key = (info.st_dev, info.st_ino)
            if key in directories and directories[key][0] != project:
                raise ValueError("同一根目录不能登记给不同项目")
            directories.setdefault(key, (project, str(root)))
    return directories


def _object(pairs):
    """拒绝 JSON 同名字段被后面的值悄悄覆盖。"""
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("登记包含重复字段")
    return data


def catalog(path, *, cwd=None):
    """全量导入需全部根有效。Hook 指定 cwd 时仅加载其上级，候选根失效则拒绝。"""
    try:
        filename = _absolute(path)
        fd = os.open(filename, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as source:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or not 0 < before.st_size <= _MAX_CATALOG):
                raise ValueError
            raw = source.read(_MAX_CATALOG + 1)
            if len(raw) != before.st_size or os.fstat(fd).st_ctime_ns != before.st_ctime_ns:
                raise ValueError
        data = json.loads(raw, object_pairs_hook=_object)
        rows = data["projects"]
        if not isinstance(rows, list) or data.get("schema_version", 1) != 1:
            raise ValueError
        roots = {item["id"]: item["roots"] for item in rows}
        if len(roots) != len(rows):
            raise ValueError
        current = _absolute(cwd) if cwd is not None else None
        result = {}
        for project, root in _index(roots, current).values():
            result.setdefault(project, []).append(root)
        return result
    except (KeyError, TypeError, OSError, ValueError, RuntimeError):
        raise ValueError("项目登记无效、存在歧义或根目录不可用") from None


def binding(roots, path):
    """从实际路径逐级向上匹配，返回最深的 (项目, 登记根目录)，无法核实则无归属。"""
    try:
        current = _absolute(path)
        index = _index(roots, current)
        for item in (current, *current.parents):
            info = item.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                match = index.get((info.st_dev, info.st_ino))
                if match:
                    return match
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
    except (OSError, TypeError, ValueError, RuntimeError):
        return None
    return None


def owner(roots, path):
    """返回唯一项目 ID，禁止未知路径自动回落到某个默认项目。"""
    match = binding(roots, path)
    return match[0] if match else None
