"""只管理用户明确选择的客户端。保留其他钩子，拒绝覆盖改动过的接入项。"""

import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import tempfile

import yaml

from .scope import _object

_ROOT = Path(__file__).resolve().parents[1]
_FILES = {"codex": ".codex/hooks.json", "claude": ".claude/settings.json",
          "dsh": ".dsh/cordis.patch.yml"}
_ID = "knowledge-brain-memory"
_PLUGIN = _ID + ".mjs"
_LIMIT = 4 * 1024 * 1024
_CONFLICT = "已存在其他安装或手动修改的知识大脑入口，请先检查客户端配置"


def _windows_home():
    """从固定的 Windows 系统程序查询当前登录用户的配置目录，不采用调用方提供的路径。"""
    shell = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
              "[Environment]::GetFolderPath('UserProfile')")
    try:
        raw = subprocess.check_output([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                                      stderr=subprocess.DEVNULL, timeout=8).decode("utf-8-sig").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise ValueError("无法定位当前 Windows 用户，请检查 WSL 互操作") from exc
    profile = PureWindowsPath(raw)
    if (not re.fullmatch(r"[a-zA-Z]:", profile.drive) or not profile.is_absolute()
            or len(profile.parts) < 2 or ".." in profile.parts or not raw.isprintable()):
        raise ValueError("无法核实 Windows 用户目录")
    return Path("/mnt", profile.drive[0].lower(), *profile.parts[1:])


def _target(client, target):
    """接入点固定在目标用户目录，所有命令参数由枚举及安装路径生成。"""
    if client not in _FILES or target not in ("windows", "wsl"):
        raise ValueError("未知的客户端或运行环境")
    if not re.fullmatch(r"/[a-zA-Z0-9_./-]+", str(_ROOT)):
        raise ValueError("请检查引擎安装目录")
    cmd = [str(_ROOT / "full"), "event", client, target]
    if target == "windows":
        distro = os.environ.get("WSL_DISTRO_NAME", "")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", distro):
            raise ValueError("从目标 WSL 发行版启动后再接入 Windows 客户端")
        cmd = ["C:/Windows/System32/wsl.exe", "-d", distro, "--exec", *cmd]
        home = _windows_home()
    else:
        home = Path.home()
    path = home / _FILES[client]
    if (not home.is_absolute() or home == home.parent or not home.is_dir()
            or path.parent.resolve() != path.parent):
        raise ValueError("客户端配置目录不可用或经过链接")
    return path, cmd


def _read(path):
    """拒绝链接、共享硬链接、特殊文件及过大配置，区分文件不存在与空文件。"""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _LIMIT:
            raise ValueError("客户端配置需要是独立的小型普通文件")
        data = stream.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError("客户端配置过大")
        return data


def _replace(path, before, after):
    """同目录暂存，落盘前再检查原文件。外部编辑或并发更新时保留用户版本。"""
    if after is not None and len(after) > _LIMIT:
        raise ValueError("写入后的客户端配置过大")
    if path.parent.resolve() != path.parent:
        raise ValueError("客户端配置目录已改变")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".kb-")
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(after or b"")
        if _read(path) != before:
            raise ValueError("客户端配置已改变，请刷新后重试")
        if after is None:
            path.unlink()
        else:
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _hooks(raw, cmd, client, target, enable):
    """只增删本安装创建的完整钩子组。已有同一事件的其他组保持原顺序。"""
    data = json.loads(raw, object_pairs_hook=_object) if raw is not None else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("客户端 hooks 配置格式不正确")
    events = data.setdefault("hooks", {})
    entry = {"type": "command", "command": " ".join(cmd), "timeout": 5}
    if client == "claude" and target == "windows":
        # 防止 Git Bash 将引擎的 Linux 绝对路径自动改写成 Windows 路径。
        entry["shell"] = "powershell"
    group = {"hooks": [entry]}
    count = 0
    changed = False
    for name in ("UserPromptSubmit", "Stop"):
        groups = events.get(name, [])
        if not isinstance(groups, list):
            raise ValueError("客户端钩子列表格式不正确")
        for item in groups:
            if not isinstance(item, dict) or not isinstance(item.get("hooks"), list):
                raise ValueError("客户端钩子组格式不正确")
            for hook in item["hooks"]:
                if not isinstance(hook, dict):
                    raise ValueError("客户端钩子格式不正确")
                if item != group and f"/full event {client} " in str(hook.get("command", "")):
                    raise ValueError(_CONFLICT)
        if group in groups:
            count += 1
            if not enable:
                events[name] = [item for item in groups if item != group]
                if not events[name]:
                    del events[name]
                changed = True
        elif enable:
            events[name] = [*groups, group]
            changed = True
    if not changed:
        return raw, count == 2
    if not events:
        del data["hooks"]
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode(), count == 2


def _dsh(raw, cmd, target, enable):
    """只插入一项 Cordis 补丁。按语法树定位列表，避免重排原 YAML、注释和表达式。"""
    text = (raw or b"").decode("utf-8")
    plugin = "./" + _PLUGIN if target == "windows" else str(_ROOT / "tools/dsh.mjs")
    row = {"insert": [{"id": _ID, "name": plugin, "config": {"command": cmd}}]}
    body = json.dumps(row, ensure_ascii=False)
    try:
        tree = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        raise ValueError("DSH 的补丁文件无法解析") from None
    if tree is not None and (not isinstance(tree, yaml.SequenceNode)
                             or any(not isinstance(row, yaml.MappingNode) for row in tree.value)):
        raise ValueError("DSH 的补丁文件应为列表")
    flow = tree is not None and tree.flow_style
    line = body + "," if flow else "- " + body + "\n"
    if _ID in text:
        # 仅移除作为顶层列表项出现的整行，不能把注释或字符串中的同名内容当作受管条目。
        if (not tree or text.count(_ID) != line.count(_ID)
                or not any(text.startswith(line, node.start_mark.index - (0 if flow else 2))
                           for node in tree.value)):
            raise ValueError(_CONFLICT)
        remaining = text.replace(line, "", 1)
        # DSH 要求存在的补丁文件必须为数组。移除最后一项后不能留下空文件阻止宿主重启。
        if not flow and len(tree.value) == 1:
            remaining = text.replace(line, "[]\n", 1)
        return (raw if enable else remaining.encode()), True
    if not enable:
        return raw, False
    # 空文件或仅有注释的文件在开头插入。非空文件的插入兼容块列表和 JSON 式行内列表。
    pos = tree.start_mark.index + int(bool(flow)) if tree else int(text.startswith("\ufeff"))
    if tree and tree.start_mark.column and not flow:
        raise ValueError("DSH 的补丁列表应从行首开始")
    return (text[:pos] + line + text[pos:]).encode(), False


def _connection(client, target, enable):
    """构造变更或只读检查；Windows DSH 从自己的用户目录加载受管插件。"""
    path, cmd = _target(client, target)
    before = _read(path)
    if client != "dsh":
        after, active = _hooks(before, cmd, client, target, enable)
    else:
        after, active = _dsh(before, cmd, target, enable)
    if client == "dsh" and target == "windows":
        plugin = path.parent / _PLUGIN
        previous = _read(plugin)
        source = (_ROOT / "tools/dsh.mjs").read_bytes()
        if previous is not None and previous != source:
            raise ValueError(_CONFLICT)
        if enable is None:
            return active and previous == source
        if enable and previous is None:
            _replace(plugin, None, source)
            try:
                if before != after:
                    _replace(path, before, after)
            except Exception:
                _replace(plugin, source, None)
                raise
            return True
        if before != after:
            _replace(path, before, after)
            if not enable and previous is not None:
                _replace(plugin, source, None)
            return True
        return False
    if enable is None:
        return active
    if before != after:
        _replace(path, before, after)
    return before != after


def installed(client, target):
    """只读核对接入项，未设置、不可读或已冲突时不显示已接入。"""
    try:
        return _connection(client, target, None)
    except (OSError, ValueError, RecursionError):
        return False


def configure(client, target, enable):
    """按用户选择接入或撤销一个客户端，不启动宿主、不代理信任确认。"""
    if type(enable) is not bool:
        raise ValueError("请明确启用或关闭")
    changed = _connection(client, target, enable)
    return dict(client=client, target=target, installed=enable, changed=changed)
