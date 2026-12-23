"""只打开同一 Linux 用户已安装的 Full 只读 MCP，标准输出留给 JSON-RPC。"""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys


def directory(value):
    """要求真实存在的绝对目录，拒绝根目录、回退分量、控制字符和符号链接。"""
    path = Path(value)
    if (path.anchor != "/" or path == path.parent or ".." in path.parts
            or not value.isprintable() or not path.is_dir() or path.resolve(strict=True) != path):
        raise SystemExit("Use an existing absolute Linux directory without symlinks.")
    return path


def check_installation(base):
    """区分正式安装与同名文件，先核实入口和本地实例，再交出标准输入输出。"""
    uid = os.getuid()
    if not re.fullmatch(r"/[a-zA-Z0-9_./-]+", str(base)):
        raise SystemExit("Use a supported Full installation path.")

    # Full 的公共环境脚本会按需创建这些目录。连接包只接入已就绪的 main 实例。
    for name in (".", "run", "run/main", "local", "local/main", "local/main/dumps", "local/main/tmp"):
        info = (base / name).lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise SystemExit("Full and its runtime directories must be private to your account (700).")
    sock = (base / "run/main/brain.sock").lstat()
    if not stat.S_ISSOCK(sock.st_mode) or sock.st_uid != uid:
        raise SystemExit("Start Full under the same Linux user before connecting.")

    # 构建时只记录本版入口文件的摘要。安装目录仍应由用户独立确认可信。
    expected = json.loads(Path(__file__).with_name("full.sha256.json").read_bytes())
    required = {"full", "tools/env.sh", "kb/__init__.py", "kb/client.py", "kb/mcp.py", "kb/scope.py"}
    if not isinstance(expected, dict) or expected.keys() != required:
        raise SystemExit("Incomplete bundle. Reinstall the official MCPB.")
    for name, digest in expected.items():
        path = base / name
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or path.resolve(strict=True) != path
                or sha256(path.read_bytes()).hexdigest() != digest):
            raise SystemExit("Full entry files must match this release and belong to your account.")
    python = base / ".venv/bin/python"
    if not os.access(base / "full", os.X_OK) or not python.is_file() or not os.access(python, os.X_OK):
        raise SystemExit("Check the Full executable and its Python environment.")


def main():
    """显式绑定项目并以独立参数启动，避免继承宿主的实例选择、项目清单和脚本环境。"""
    if sys.platform != "linux" or os.getuid() == 0 or os.getuid() != os.geteuid():
        raise SystemExit("Run inside Ubuntu as the non-root user who installed Full.")
    if len(sys.argv) != 4 or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", sys.argv[2]):
        raise SystemExit("Set full_dir, a valid project_id and project_root in the MCP client.")
    base = directory(sys.argv[1])
    root = directory(sys.argv[3])
    check_installation(base)
    os.chdir(base)
    # 不启动服务、不调用 shell 解析用户输入。路径中若有空格或特殊字符，仍是单个参数。
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "VFULL_PROFILE": "main"}
    os.execve("./full", ["./full", "mcp", sys.argv[2], str(root)], env)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError):
        # 不把本地路径、项目名或异常栈回传给客户端。
        sys.exit("Check the bundle, project root and running Full installation. Run ./full status in Full.")
