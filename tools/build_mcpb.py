"""从公开仓库的固定文件生成可复现的 MCPB 与独立的 Registry 登记文件。"""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
FULL_FILES = ("full", "tools/env.sh", "kb/__init__.py", "kb/client.py", "kb/mcp.py", "kb/scope.py")
SCHEMA = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"


def source(name):
    """只读仓内真实文件，避免把指向外部路径的软链接内容装入公开包。"""
    path = ROOT / name
    if not path.is_file() or path.resolve(strict=True) != path:
        raise SystemExit(f"Missing or unsafe release input: {name}")
    return path.read_bytes()


def json_bytes(data):
    """固定 JSON 缩进、编码和行尾，确保校验时能逐字节复现。"""
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def bundle(manifest):
    """显式列出所有归档条目，排除运行数据、依赖环境和含最终摘要的 server.json。"""
    checksums = {name: sha256(source(name)).hexdigest() for name in FULL_FILES}
    contents = {
        "manifest.json": manifest,
        "server/launch.py": source("mcpb/server/launch.py"),
        "server/full.sha256.json": json_bytes(checksums),
        "README.md": source("mcpb/README.md"),
        "LICENSE": source("LICENSE"),
        "THIRD_PARTY_NOTICES.md": source("THIRD_PARTY_NOTICES.md"),
    }
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in contents.items():
            # 使用固定时间、Unix 普通文件权限和无压缩模式，消除时区、umask 与压缩库差异。
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return output.getvalue()


def registry(manifest, filename, digest):
    """构造 Registry 记录，版本、展示信息和下载地址取自同一份公开清单。"""
    repo = manifest["repository"]["url"]
    version = manifest["version"]
    return json_bytes({
        "$schema": SCHEMA,
        "name": "io.github.lzsyt/knowledge-brain",
        "title": manifest["display_name"],
        "description": manifest["description"],
        "repository": {"url": repo, "source": "github"},
        "version": version,
        "packages": [{
            "registryType": "mcpb",
            "identifier": f"{repo}/releases/download/v{version}/{filename}",
            "fileSha256": digest,
            "transport": {"type": "stdio"},
        }],
    })


def main():
    """先构建归档字节再计算摘要，校验模式只比对已有文件，不创建或修复任何输出。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--server-json", type=Path, default=ROOT / "server.json")
    parser.add_argument("--check", action="store_true", help="Verify both existing files without writing.")
    args = parser.parse_args()

    raw = source("mcpb/manifest.json")
    manifest = json.loads(raw)
    data = bundle(raw)
    digest = sha256(data).hexdigest()
    filename = f"knowledge-brain-{manifest['version']}.mcpb"
    metadata = registry(manifest, filename, digest)
    for path, expected in ((args.output_dir / filename, data), (args.server_json, metadata)):
        if path.is_symlink():
            raise SystemExit(f"Refusing symlink output: {path.name}")
        if args.check:
            if not path.is_file() or path.read_bytes() != expected:
                raise SystemExit(f"Missing or mismatched release file: {path.name}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(expected)
    print(f"{digest}  {filename}")


if __name__ == "__main__":
    main()
