"""本地受信控制台。所有可写操作都与 MCP 分离，文本由 stdin 提供。"""
import argparse
import json
import os
import sys
from pathlib import Path

from .api import Brain
from .initialize import initialize, PreviewChanged
from . import database, portable, scope, client


def main():
    """固定项目与目录，写入不可由 MCP 请求触发，参数从 JSON 读入。"""
    parser = argparse.ArgumentParser(description="工程记忆控制台（JSON 输入输出）", allow_abbrev=False)
    parser.add_argument("action", choices=("register", "remember", "capture", "review", "read",
                                          "history", "search", "reindex", "audit", "ingest",
                                          "catalog", "import", "export", "pending"))
    parser.add_argument("catalog_path", nargs="?", type=Path)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--source", choices=("markdown", "codex", "both"), help="import 初始化本地知识，默认仅预览")
    parser.add_argument("--confirm", help="传入同一来源的预览摘要后才写入待审记录")
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--project", default=os.getenv("KB_PROJECT"))
    parser.add_argument("--root", default=os.getenv("KB_ROOT"), type=Path)
    args = parser.parse_args()
    if args.source and (args.action != "import" or args.file is not None or args.after):
        parser.error("请单独使用 import --source，不可与交换文件或分页参数混用")
    if args.confirm is not None and not args.source:
        parser.error("--confirm 仅用于 import --source")
    if args.action == "catalog":
        if not args.catalog_path or not args.catalog_path.is_absolute():
            parser.error("需要项目登记文件的绝对路径")
        with database.connect() as conn:
            result = database.register(conn, scope.catalog(args.catalog_path))
        print(json.dumps(result))
        return
    if args.catalog_path:
        parser.error("多余的输入")
    if not args.project or not args.root or not args.root.is_absolute():
        parser.error("需要项目标识和绝对根目录")
    action = args.action
    readonly = action in ("read", "history", "search", "audit", "export", "pending")
    if args.source:
        readonly = args.confirm is None
    brain = Brain(args.project, args.root, readonly=readonly, register=action == "register")
    if action == "register":
        result = {"project": brain.project}
    elif args.source:
        result = initialize(brain, args.source, args.confirm)
    elif action in ("import","export"):
        if not args.file or not args.file.is_absolute():
            parser.error("需要 --file 指定绝对路径")
        transfer = portable.export_file if action=="export" else portable.import_file
        result = transfer(brain, args.file)
    elif action == "reindex":
        result = brain.reindex()
    elif action == "pending":
        result = brain.pending(args.after)
    elif action == "audit":
        result = brain.audit()
    elif action == "ingest":
        # 明确启用时接收宿主提供的逐行事件。只取同项目的用户发言，不读取会话目录。
        result = {"events": 0, "skipped": 0, "stored": 0}
        while True:
            line = sys.stdin.buffer.readline(65537)
            if not line:
                break
            if len(line) > 65536:
                raise ValueError("输入单行过长")
            item = json.loads(line)
            result["events"] += 1
            if (not isinstance(item, dict) or item.get("project") != args.project
                    or item.get("role") != "user" or not isinstance(item.get("text"), str)):
                result["skipped"] += 1
                continue
            added = brain.capture(item["text"], topic=item.get("topic"))
            result["stored"] += len(added)
            if not added:
                result["skipped"] += 1
    else:
        maximum = 13*1024*1024 if action=="remember" else 512*1024
        raw = sys.stdin.buffer.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError("输入过长")
        fields = json.loads(raw)
        if not isinstance(fields, dict):
            raise ValueError("需要 JSON 对象")
        if action in ("search", "read", "history"):
            result = client.request(action, {"project":brain.project, "root":str(brain.root),
                                            "arguments":fields})
        else:
            result = getattr(brain, action)(**fields)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except PreviewChanged:
        print(json.dumps({"error": "PreviewChanged", "message": "来源或预览摘要已变化，请重新预览"},
                         ensure_ascii=False), file=sys.stderr)
        sys.exit(66)
    except Exception as error:
        print(json.dumps({"error": type(error).__name__, "message": "未完成，请检查输入、证据与项目登记"}), file=sys.stderr)
        sys.exit(1)
