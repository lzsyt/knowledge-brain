"""合成事件覆盖跨轮配对、意图判断与历史编号，不访问用户目录或运行实例。"""

from contextlib import nullcontext
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from kb import chat_index, chat_log, chat_search, hook
from kb.api import Brain
from tests.chat import message, write_source


class ChatTests(unittest.TestCase):
    """只在一次性目录运行，连同同目录中断和子仓边界一起回归。"""

    def setUp(self):
        """固定事件时间和已登记根。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = "fixture", str(self.root)
        self.now = datetime(2030, 6, 4, tzinfo=timezone.utc)
        self.ask = message(self.now, "user", "如何处理订单批次？")
        self.answer = message(self.now, "assistant", "按到货时间分批。", phase="final_answer")

    def pairs(self, *records):
        """在内存中按行模拟真实 JSONL 分隔。"""
        stream = BytesIO(b"".join(json.dumps(item).encode()+b"\n" for item in records))
        return list(chat_log._pairs(stream, self.target, str(self.root)))

    def test_abort_and_project_change(self):
        """中断、项目漂移、被过滤的新问题均不能把下一轮的答复接到旧问题。"""
        for item in [
            {"type": "event_msg", "payload": {"type": "turn_aborted"}},
            {"type": "turn_context", "payload": {"cwd": str(self.root), "turn_id": "another"}},
            {"type": "turn_context", "payload": {"cwd": "/other"}},
            {"type": "turn_context", "payload": {"project_id": "other"}},
            message(self.now, "user", "<environment_context>host</environment_context>"),
            message(self.now, "user", "别把这句记下。"),
            message(self.now, "user", "password=not-a-real-value"),
            {},
        ]:
            with self.subTest(boundary=item):
                self.assertEqual(self.pairs(self.ask, item, self.answer), [])

    def test_final_only(self):
        """忽略工具和中间消息，只保留新问题及其首条最终回复。"""
        later = message(self.now, "user", "重新分批要等多久？")
        middle = message(self.now, "assistant", "中间回复", phase="commentary")
        tool = {"type": "response_item", "payload": {"type": "function_call_output", "output": "示例"}}
        pairs = self.pairs(self.ask, later, middle, tool, self.answer, self.answer)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0][0][2], "重新分批要等多久？")
        self.assertEqual(pairs[0][1][2], "按到货时间分批。")

    def test_partial_tail_and_large_attachment(self):
        """末尾半行不形成记录。图片之外的可见文本仍可读。"""
        packet = BytesIO(b'{"unfinished":')
        self.assertIsNone(chat_log.next_event(packet))
        self.assertEqual(packet.tell(), 0)
        self.ask["payload"]["content"].append({"type": "input_image", "image_url": "x" * chat_log.BLOCK})
        self.assertEqual(self.pairs(self.ask, self.answer)[0][0][2], "如何处理订单批次？")

    def test_nested_and_link(self):
        """未登记子仓和符号链接不能借用父项目身份。"""
        nested = self.root / "nested"
        (nested / ".git").mkdir(parents=True)
        path = write_source(self.root, "nested", nested, [self.ask, self.answer])
        roots = {"fixture": [str(self.root)]}
        self.assertEqual(list(chat_log.turns(self.root, path.name, roots, self.target)), [])
        link = self.root / "link.jsonl"
        link.symlink_to(path)
        with self.assertRaises((OSError, ValueError)):
            list(chat_log.turns(self.root, link.name, roots, self.target))

    def test_no_unwanted_lookup(self):
        """明确拒绝或只是提醒下一步时，连聊天查询都不发起。"""
        brain = Mock()
        for prompt in ("不要查聊天记录。还记得订单批次吗？", "别看对话。上次说过什么？",
                       "Don't read my chats. Do you remember the last batch?",
                       "你记得给消息队列发消息。", "上周订单为什么延迟了？"):
            self.assertIsNone(chat_search.hint(brain, prompt, "another"))
        brain.db.assert_not_called()

    def test_identifiers(self):
        """短号、并列编号和后缀必须同时命中。"""
        for a, b in (("1234", "5678"), ("#123、#124", "#123、#125"),
                     ("AB123.1", "AB123.2"), ("AB123", "AB123-1")):
            self.assertFalse(chat_search._numbers(a).issubset(chat_search.words(b)))
        self.assertTrue(chat_search._numbers("ab123.1").issubset(chat_search.words("AB123.1")))

    def test_history_prioritizes_distinct_topics(self):
        """追溯任务时先展示不同主题。同一主题的其余修订仍能补齐名额。"""
        brain = Mock(project="fixture")
        brain.db.return_value = nullcontext(Mock())
        brain._detail.side_effect = lambda db, row, full: row["id"]
        rows = [{"topic": "A", "id": 3}, {"topic": "A", "id": 2}, {"topic": "B", "id": 1}]
        with patch("kb.api.encoder", side_effect=RuntimeError), patch("kb.retrieval.search", return_value=rows):
            results = Brain.search(brain, "发货", category="workflow", include_history=True, limit=3)
            self.assertEqual(results["hits"], [3, 1, 2])
            ordinary = Brain.search(brain, "发货", category="workflow", limit=2)
            self.assertEqual(ordinary["hits"], [3, 2])

    def test_no_daytime_scan(self):
        """非夜间窗口不访问存储，也不扫描文件。"""
        with patch.object(chat_index.database, "connect") as db:
            for hour, minute in ((0, 0), (2, 29), (3, 0), (12, 0)):
                at = self.now.astimezone(chat_index.ZONE).replace(hour=hour, minute=minute)
                self.assertIsNone(chat_index.nightly(at))
            db.assert_not_called()

    def test_declining_storage(self):
        """补充简短的中文拒绝表达，避免把普通名词当作命令。"""
        for phrase in ("不要记下这条。", "请不要写入知识库。", "这个别存。", "不用记。"):
            self.assertTrue(hook.capture_declined(phrase))
        self.assertFalse(hook.capture_declined("新增字段别名，记录库存。"))
