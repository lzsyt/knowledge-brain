"""根据显式公开源码清单生成可复现的 VFull 源码包与 SHA-256。"""

import argparse
import gzip
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = "knowledge-brain-4.2.1-ubuntu-x86_64.tar.gz"
# 默认不包含新增文件。运行环境、数据库、模型、日志、报告和任何本地配置均不参与打包。
FILES = sorted("""
.gitignore .gitattributes LICENSE README.en.md CONTRIBUTING.md THIRD_PARTY_NOTICES.md
docs/guide.zh-CN.md docs/windows.png
windows/Bridge.cs windows/Program.cs windows/Desktop.cs windows/Desktop.xaml windows/bridge.sh windows/build.cmd windows/README.md
mcpb/README.md mcpb/manifest.json mcpb/server/launch.py tools/build_mcpb.py server.json
full README.md requirements-bge.lock requirements-llamaindex.lock examples/delivery.ini sql/schema.sql
kb/__init__.py kb/api.py kb/cli.py kb/client.py kb/database.py kb/evidence.py kb/hook.py
kb/learn.py kb/llama_fusion.py kb/maintenance.py kb/mcp.py kb/model.py kb/portable.py kb/retrieval.py
kb/scope.py kb/service.py kb/initialize.py
kb/chat_log.py kb/chat_index.py kb/chat_search.py tests/test_chat.py tests/chat.py
kb/automatic.py kb/event.py kb/conversation.py kb/connect.py kb/summarize.py
tools/get-summary-model.sh tools/dsh.mjs tests/test_connect.py tests/test_summarize.py tests/automatic.py
tests/__init__.py tests/acceptance.py tests/client.py tests/compare.py tests/demo.py
tests/features.py tests/full_acceptance.py tests/holdout.py tests/integration.py tests/recovery.py
tests/lifecycle41.py tests/independent41.py tests/scale.py tests/test_evidence.py tests/test_hook.py tests/test_models.py
tests/test_fusion.py tests/test_initialize.py tests/test_portable.py tests/test_retrieval.py tests/test_scope.py
tools/setup.sh tools/env.sh tools/launch.sh tools/pg.sh tools/service.sh tools/get-model.sh
tools/check.sh tools/backup.sh tools/package.py
""".split())


def build():
    """冻结路径顺序、时间、权限及所有者。只接受根目录下无符号链接的普通文件。"""
    stream = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|", format=tarfile.USTAR_FORMAT) as archive:
            for name in FILES:
                path = ROOT / name
                if not path.is_file() or path.resolve() != path or path.stat().st_size > 1024 * 1024:
                    raise ValueError(f"清单文件缺失、路径异常或超出源码大小限制，{name}")
                data = path.read_bytes()
                info = tarfile.TarInfo(name)
                info.mode = 0o700 if name == "full" or name.endswith(".sh") else 0o600
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return stream.getvalue()


def verify(data):
    """完整验证压缩流、清单、文件类型与源文件字节，校验时不解包到磁盘。"""
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)), mode="r:") as archive:
        if archive.getnames() != FILES or len(FILES) != len(set(FILES)):
            raise ValueError("源码清单不一致")
        for member in archive:
            if not member.isfile() or archive.extractfile(member).read() != (ROOT / member.name).read_bytes():
                raise ValueError(f"包内源文件校验失败，{member.name}")


def main():
    """写入用户指定的绝对路径。重复构建可复用相同文件，不覆盖不同版本。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="源码包输出目录的绝对路径")
    directory = parser.parse_args().directory
    if not directory.is_absolute():
        parser.error("输出目录必须使用绝对路径")
    data = build()
    verify(data)
    digest = hashlib.sha256(data).hexdigest()
    target = directory / BUNDLE
    checksum = directory / (BUNDLE + ".sha256")
    entries = ((target, data), (checksum, f"{digest}  {BUNDLE}\n".encode()))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path, contents in entries:
        if path.is_symlink() or path.exists() and (not path.is_file() or path.read_bytes() != contents):
            raise FileExistsError(f"拒绝覆盖已有文件，{path}")
    for path, contents in entries:
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(contents)
        if path.read_bytes() != contents:
            raise OSError(f"写入后校验失败，{path}")
    print(f"{digest}  {target}  ({len(FILES)} files, {len(data)} bytes)")


if __name__ == "__main__":
    main()
