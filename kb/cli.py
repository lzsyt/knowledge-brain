"""本地受信控制台。所有可写操作都与 MCP 分离，文本由 stdin 提供。"""
import argparse
import json
import os
import sys
from pathlib import Path

from .api import Brain
from .initialize import initialize, PreviewChanged, source_names
from . import database, portable, scope, client


def _interactive_import(brain, source):
    """预览后才询问写入意愿，取消或输入结束时不打开写事务。"""
    print(f"项目 {brain.project}  ·  {brain.root}", file=sys.stderr)
    print("正在检查所选来源，尚未写入…", file=sys.stderr)
    report = initialize(brain, source)
    total = report["markdown"] + report["archive"] + report["codex"]
    print(f"预计新增 {total} 条，普通文档 {report['markdown']} 份，归档 {report['archive']} 份，"
          f"Codex 用户原句 {report['codex']} 条。重复 {report['duplicates']} 条，"
          f"跳过 {report['skipped']} 个文件或目录。", file=sys.stderr)
    for path in report["examples"]:
        print(f"  {path}", file=sys.stderr)
    if not total:
        print("没有新增记录。请核对项目目录、所选来源或已有知识。", file=sys.stderr)
        return
    print("将以上资料写入本机 PostgreSQL 并标记为待审？[y/N] ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().casefold() not in ("y", "yes", "是"):
        print("已取消，未写入。", file=sys.stderr)
        return
    # 确认后仍走同一摘要复核逻辑，避免扫描结果在等待期间发生变化。
    writer = Brain(brain.project, brain.root, register=False)
    result = initialize(writer, source, report["preview"])
    print(f"已写入 {result['stored']} 条，可用 ./full pending 查看或用 ./full search 检索。", file=sys.stderr)


def main():
    """固定项目与目录，写入不可由 MCP 请求触发，参数从 JSON 读入。"""
    parser = argparse.ArgumentParser(description="工程记忆控制台（JSON 输入输出）", allow_abbrev=False)
    parser.add_argument("action", choices=("register", "remember", "capture", "review", "read",
                                          "history", "search", "reindex", "audit", "ingest",
                                          "catalog", "import", "export", "pending"))
    parser.add_argument("catalog_path", nargs="?", type=Path)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--source", help="import 选择 codex、archive、markdown，逗号组合或 all。both 仅指普通文档和会话")
    confirmation = parser.add_mutually_exclusive_group()
    confirmation.add_argument("--confirm", help="传入同一来源的预览摘要后才写入待审记录")
    confirmation.add_argument("--interactive", action="store_true", help="预览后交互确认，默认取消")
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--project", default=os.getenv("KB_PROJECT"))
    parser.add_argument("--root", default=os.getenv("KB_ROOT"), type=Path)
    args = parser.parse_args()
    if args.source is not None:
        if args.action != "import" or args.file is not None or args.after:
            parser.error("请单独使用 import --source，不可与交换文件或分页参数混用")
        try:
            source_names(args.source)
        except ValueError as error:
            parser.error(str(error))
    elif args.confirm is not None or args.interactive:
        parser.error("--confirm 和 --interactive 仅用于 import --source")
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
    elif args.interactive:
        return _interactive_import(brain, args.source)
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
