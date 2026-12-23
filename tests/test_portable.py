"""不连接数据库，使用虚构项目核对交换格式、权限和导入边界。"""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

from kb.portable import FORMAT, export_file, import_file


class PortableTests(unittest.TestCase):
    def setUp(self):
        """模拟已绑定的只读游标及按来源指针判重的候选写入接口。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "records.jsonl"
        self.brain = MagicMock(project="demo")
        self.cursor = self.brain.db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        self.rows = [
            dict(project="demo", id=i, topic="queue", title="队列", body=f"虚构队列策略 {i}",
                 version=i, kind="decision", state=state, evidence={"type": "manual"},
                 created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
            for i, state in enumerate(("confirmed", "superseded", "rejected", "candidate"), 1)
        ]
        self.rows[0]["evidence"] = {
            "type": "file", "root": "/example/private", "path": "src/demo.py", "start": 2,
            "end": 3, "sha256": "a" * 64, "excerpt_sha256": "b" * 64, "commit": "c" * 40,
        }
        self.rows[1]["evidence"] = {"type": "discussion", "line": 8, "sha256": "d" * 64}
        self.cursor.__iter__.return_value = self.rows
        self.seen = {}

        def save(**fields):
            """仅接收普通候选参数，不允许携带确认、替代或执行参数。"""
            self.assertEqual(set(fields), {"topic", "body", "title", "kind", "source"})
            key = fields["source"]["ref"]
            if key in self.seen:
                self.assertEqual(self.seen[key], fields)
                return None
            self.seen[key] = fields
            return {"state": "candidate"}

        self.brain.import_record.side_effect = save

    def test_roundtrip(self):
        """文件里的来源保留原状态，写入 API 只接收追溯元数据和正文。"""
        receipt = export_file(self.brain, self.file)
        self.assertEqual(receipt["exported"], 4)
        self.assertEqual(self.cursor.execute.call_args.args[1], ("demo",))
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        raw = self.file.read_bytes()
        self.assertNotIn(b"/example/private", raw)
        line, payload = raw.split(b"\n", 1)
        self.assertEqual(json.loads(line), {"project": "demo", "format": FORMAT, "count": 4,
                                           "sha256": sha256(payload).hexdigest()})
        self.assertEqual(import_file(self.brain, self.file)["imported"], 4)
        self.assertEqual(import_file(self.brain, self.file)["skipped"], 4)
        items = list(self.seen.values())
        for item, old in zip(items, self.rows, strict=True):
            source = item["source"]
            self.assertEqual(source["type"], "import")
            for field in ("project", "id", "version", "state"):
                self.assertEqual(source[field], old[field])
            self.assertEqual(source["sha256"], sha256(old["body"].encode()).hexdigest())
        self.assertEqual(items[0]["source"]["proof"]["excerpt_sha256"], "b" * 64)
        self.assertEqual(items[1]["source"]["proof"]["line"], 8)

    def test_local_initialization(self):
        """历史会话的本地定位不外发，带绝对路径的自动导入原文跳过并计数。"""
        self.rows[0]["evidence"]["origin"] = "markdown"
        self.rows[0]["body"] = "部署用例 /example/private/data"
        self.rows[1]["evidence"].update(origin="codex", file_id="local-only", event_line=123)
        result = export_file(self.brain, self.file)
        self.assertFalse(result["complete"])
        self.assertEqual(result["skipped_restricted"], 1)
        self.assertNotIn("local-only", self.file.read_text())
        self.assertNotIn("/example/private", self.file.read_text())

    def test_project_archive_proof(self):
        """导出归档保持相对定位，交换时不能混入其他隐藏目录。"""
        self.rows[0]["evidence"].update(origin="archive", path="service/.codex/project/readme.md")
        self.assertTrue(export_file(self.brain, self.file)["complete"])
        self.assertEqual(import_file(self.brain, self.file)["imported"], 4)
        item = next(iter(self.seen.values()))
        self.assertEqual(item["source"]["proof"]["path"], "service/.codex/project/readme.md")
        self.rows[0]["evidence"]["path"] = ".codex/sessions/notes.md"
        with self.assertRaises(ValueError):
            export_file(self.brain, self.file.with_name("hidden.jsonl"))

    def test_repeat_export(self):
        """跨版本再次导出不会把原始依据改成中转实例内的新编号。"""
        export_file(self.brain, self.file)
        import_file(self.brain, self.file)
        for row, item in zip(self.rows, self.seen.values(), strict=True):
            row.update(id=100 + row["id"], state="candidate", evidence=item["source"])
        other = self.file.with_name("reexport.jsonl")
        export_file(self.brain, other)
        self.assertEqual(other.read_bytes(), self.file.read_bytes())

    def test_local_review_propagates_without_promoting(self):
        """本地拒绝收紧可用范围，本地确认不能提升原候选，也不能复活已失效的来源。"""
        export_file(self.brain, self.file)
        import_file(self.brain, self.file)
        originals = [item["source"] for item in self.seen.values()]
        for row, source in zip(self.rows, originals, strict=True):
            row.update(id=row["id"] + 100, evidence=source, state="confirmed")
        self.rows[0]["state"] = "rejected"
        relay = self.file.with_name("relay.jsonl")
        export_file(self.brain, relay)
        self.assertEqual(originals[0]["state"], "confirmed")
        self.seen.clear()
        import_file(self.brain, relay)
        received = [item["source"] for item in self.seen.values()]
        self.assertEqual(received, [dict(originals[0], state="rejected"), *originals[1:]])
        # 即便下一个实例只创建了待审记录，第三次导出也不能抹掉已传递的拒绝。
        for row, source in zip(self.rows, received, strict=True):
            row.update(evidence=source, state="candidate")
        third = self.file.with_name("third.jsonl")
        export_file(self.brain, third)
        self.assertEqual(third.read_bytes(), relay.read_bytes())

    def test_negative_reasons(self):
        """所有负向状态均可传出，退役件被下游隔离为拒绝时仍可追溯退役原因。"""
        self.rows[1]["state"] = "retired"
        export_file(self.brain, self.file)
        import_file(self.brain, self.file)
        originals = [item["source"] for item in self.seen.values()]
        states = ("superseded", "rejected", "confirmed", "retired")
        for row, source, state in zip(self.rows, originals, states, strict=True):
            row.update(evidence=source, state=state)
        relay = self.file.with_name("negative.jsonl")
        export_file(self.brain, relay)
        self.seen.clear()
        import_file(self.brain, relay)
        expected = ("superseded", "retired", "rejected", "retired")
        self.assertEqual([item["source"] for item in self.seen.values()],
                         [dict(old, state=new) for old, new in zip(originals, expected, strict=True)])

    def test_invalid_source_not_masked_by_local_rejection(self):
        """本地拒绝不能使异常状态或额外字段绕过原格式白名单。"""
        export_file(self.brain, self.file)
        import_file(self.brain, self.file)
        original = next(iter(self.seen.values()))["source"]
        target = self.file.with_name("invalid.jsonl")
        for edit in ({"state": "unknown"}, {"state": "retired", "approved": True}):
            self.rows[0].update(evidence={**original, **edit}, state="rejected")
            with self.assertRaises(ValueError):
                export_file(self.brain, target)
            self.assertFalse(target.exists())

    def test_existing_file_and_links(self):
        """不覆盖文件，不读链接重定向的输入。"""
        export_file(self.brain, self.file)
        before = self.file.read_bytes()
        with self.assertRaises(ValueError):
            export_file(self.brain, self.file)
        self.assertEqual(self.file.read_bytes(), before)
        alias = self.file.with_name("alias")
        alias.symlink_to(self.file)
        with self.assertRaises(ValueError):
            import_file(self.brain, alias)
        alias.unlink()
        alias.hardlink_to(self.file)
        with self.assertRaises(ValueError):
            import_file(self.brain, self.file)

    def test_refuse_export(self):
        """不接受来源项目不一致、原始凭据或绝对路径，错误中不回显正文。"""
        for change in ({"project": "other"}, {"body": "API_KEY=sample_placeholder"},
                       {"body": "参见 /example/secret"}, {"body": r"C:\Users\example"}):
            saved = self.rows[-1].copy()
            self.rows[-1].update(change)
            with self.subTest(field=list(change)[0]), self.assertRaises(ValueError) as error:
                export_file(self.brain, self.file)
            self.assertNotIn(next(iter(change.values())), str(error.exception))
            self.assertFalse(self.file.exists())
            self.rows[-1] = saved

    def test_invalid_record(self):
        """即便重新计算文件摘要，末条不合法时也必须在首条写入前拒绝。"""
        export_file(self.brain, self.file)
        header, *rows = map(json.loads, self.file.read_bytes().splitlines())
        for edit in ({"project": "other"}, {"sha256": "f" * 64},
                     {"root": "/example/private"}, {"state": "authorized"}):
            source = {**rows[-1]["source"], **edit}
            payload = [*rows[:-1], {**rows[-1], "source": source}]
            data = "".join(json.dumps(row) + "\n" for row in payload).encode()
            header["sha256"] = sha256(data).hexdigest()
            self.file.write_bytes(json.dumps(header).encode() + b"\n" + data)
            with self.assertRaises(ValueError):
                import_file(self.brain, self.file)
        self.brain.import_record.assert_not_called()

    def test_truncated_and_cross_project(self):
        """只有完整的同项目文件能导入。"""
        export_file(self.brain, self.file)
        self.brain.project = "another"
        with self.assertRaises(ValueError):
            import_file(self.brain, self.file)
        self.brain.project = "demo"
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            import_file(self.brain, self.file)
        self.brain.import_record.assert_not_called()
