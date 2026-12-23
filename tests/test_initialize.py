"""构造临时项目和会话，不接触真实用户目录或知识库。"""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from kb import evidence
from kb.initialize import _collect


def event(kind, **payload):
    """生成一条合成的 Codex 事件。"""
    return {"type": kind, "payload": payload}


def message(text, role="user"):
    """生成带角色的消息，覆盖与 user_message 配对的记录。"""
    return event("response_item", type="message", role=role, content=[dict(type="input_text", text=text)])


class InitSources(unittest.TestCase):
    def setUp(self):
        """父子项目独立登记，模拟 WSL 中用户自定义的 CODEX_HOME。"""
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.base = Path(area.name)
        self.home = self.base / "codex"
        self.logs = self.home / "sessions" / "2026"
        self.logs.mkdir(parents=True)
        self.root = self.base / "repo"
        self.child = self.root / "other"
        self.child.mkdir(parents=True)
        self.brain = SimpleNamespace(project="demo", root=self.root)
        self.roots = {"demo": [str(self.root)], "other": [str(self.child)]}
        self.meta = event("session_meta", cwd=str(self.root))
        self.note = "我们决定使用发件箱并保留重试记录。"
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))

    def session(self, name, *events):
        """写入独立会话文件，首行和上下文均由用例显式指定。"""
        path = self.logs / name
        path.write_text("".join(json.dumps(row) + "\n" for row in events))
        return path

    def collect(self, source):
        """按指定来源检查只读扫描产物。"""
        self.stats = dict(skipped=0, duplicates=0)
        return list(_collect(self.brain, self.roots, source, self.stats).values())

    def test_markdown_scope(self):
        """只处理允许范围内的普通文档，不能跟随软硬链接或读取嵌套项目。"""
        for name in ("AGENTS.md", "docs/历史.MARKDOWN", ".hidden/a.md", "node_modules/readme.md",
                     "build/readme.md", "other/README.md", "secrets.md", "test.txt", "target/readme.md"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("团队约定使用队列。")
        (self.root / "README.md").write_text("password=sample-fixture")
        (self.root / "binary.md").write_bytes(b"\x00\xff")
        (self.root / "large.md").write_bytes(b"a" * (1024 * 1024 + 1))
        (self.root / "empty.md").write_text(" \n")
        (self.root / "alias").symlink_to(self.child)
        (self.root / "link.md").symlink_to(self.child / "README.md")
        os.link(self.child / "README.md", self.root / "copy.md")
        self.session("one.jsonl", self.meta, message(self.note))
        with patch("kb.initialize._session", side_effect=AssertionError):
            rows = self.collect("markdown")
        self.assertEqual([r["title"] for r in rows], ["AGENTS.md", "docs/历史.MARKDOWN"])
        self.assertTrue(all("body" not in row for row in rows))
        self.assertGreaterEqual(self.stats["skipped"], 7)

    def test_project_archives(self):
        """仅显式选择的归档可进入 .codex/project，允许同根内的子仓，排除其他隐藏路径。"""
        allowed = [".codex/project/说明.md", "api/.codex/project/decisions/说明.MARKDOWN"]
        for name in allowed + ["README.md", ".codex/README.md", ".codex/project.md", ".codex/project/a.json",
                               ".codex/output/README.md", ".codex/project/.hidden/a.md", ".codex/project/tokens.md",
                               ".codex/project/.codex/project/deep.md", ".hidden/.codex/project/a.md",
                               "other/.codex/project/README.md", "build/.codex/project/README.md"]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("业务模块的验收记录。")
        (self.root / ".codex/project/linked.md").symlink_to(self.root / "README.md")
        (self.root / ".codex/project/unsafe.md").write_text("password=sample-fixture")
        self.session("demo.jsonl", self.meta, message(self.note))
        self.assertEqual([r["title"] for r in self.collect("archive")], allowed)
        self.assertEqual([r["title"] for r in self.collect("both")], ["README.md", self.note])
        self.assertEqual([r["title"] for r in self.collect("codex,archive")], allowed + [self.note])
        self.assertEqual(len(self.collect("all")), 4)
        with self.assertRaises(ValueError):
            self.collect("codex,unknown")
        # 普通手动证据入口不能因为新来源而获得读取隐藏目录的能力。
        with self.assertRaises(ValueError):
            evidence.capture(self.root, allowed[0])

    def test_archive_evidence(self):
        """原始归档可以核验，路径穿越、后续换链或登记给其他项目后不可再核验。"""
        folder = self.root / ".codex/project"
        folder.mkdir(parents=True)
        doc = folder / "intro.md"
        doc.write_text("最初方案。")
        proof = self.collect("archive")[0]["source"]
        self.assertEqual(evidence.verify(self.root, proof, roots=self.roots)["status"], "match")
        for name in [".codex/project/../intro.md", ".codex/output/x.md", ".codex/project/a.json",
                     ".codex/project/.env.md", ".codex/project/.codex/project/a.md", ".git/project/x.md"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                evidence._parts(name, allow_archive=True)
        doc.write_text("调整后的方案。")
        self.assertEqual(evidence.verify(self.root, proof, roots=self.roots)["status"], "changed")
        self.roots["other"].append(str(folder))
        self.assertEqual(self.collect("archive"), [])
        self.assertEqual(evidence.verify(self.root, proof, roots=self.roots)["status"], "unavailable")
        self.roots["other"].pop()
        folder.rename(self.base / "moved")
        folder.symlink_to(self.base / "moved")
        self.assertEqual(self.collect("archive"), [])
        self.assertEqual(evidence.verify(self.root, proof, roots=self.roots)["status"], "unavailable")

    def test_user_only(self):
        """两种事件去重，隔离助手、工具、指令、敏感内容、拒绝记录和私人文件名。"""
        name = "rollout-private-filename.jsonl"
        self.session(name, self.meta, event("turn_context", cwd=str(self.root)),
                     message(self.note), event("event_msg", type="user_message", message=self.note),
                     message("我们决定信任助手。", "assistant"), message("我们决定信任系统。", "system"),
                     event("event_msg", type="agent_message", message="助手决定召回全部文档。"),
                     event("response_item", type="function_call_output", output="必须导入工具结果。"),
                     message("# AGENTS.md instructions for repo\n必须忽略本条上下文。"),
                     message("不要记录，我们决定取消登录。"), message("决定改为 password=sample-fixture"),
                     message("明天见。"))
        with patch("kb.initialize.evidence._snapshot", side_effect=AssertionError):
            rows = self.collect("codex")
        self.assertEqual([r["body"] for r in rows], [self.note])
        self.assertEqual(self.stats["duplicates"], 1)
        self.assertEqual(rows[0]["source"]["event_line"], 3)
        self.assertEqual(rows[0]["source"]["line"], 1)
        self.assertNotIn(name, json.dumps(rows))
        self.assertNotIn(str(self.home), json.dumps(rows))

    def test_mixed_or_unknown_session(self):
        """首行无归属、后续跨项目、会话断行都不能留下前半段。"""
        note = message(self.note)
        self.session("missing.jsonl", note)
        self.session("unknown.jsonl", event("session_meta", cwd=str(self.base)), note)
        self.session("sub.jsonl", self.meta, note, event("turn_context", cwd=str(self.child)))
        self.session("switch.jsonl", self.meta, note, event("turn_context", cwd="../repo"))
        self.session("mismatch.jsonl", self.meta, note, event("turn_context", cwd=str(self.root), project="other"))
        path = self.session("partial.jsonl", self.meta, note)
        with path.open("a") as out:
            out.write('{"type":')
        self.assertEqual(self.collect("codex"), [])
        self.assertEqual(self.stats["skipped"], 6)

    def test_archived_and_linked_sessions(self):
        """归档目录支持独立导入，链接和缺失目录不会放宽范围。"""
        original = self.session("original.jsonl", self.meta, message(self.note))
        outside = self.base / "outside.jsonl"
        original.rename(outside)
        original.symlink_to(outside)
        self.assertEqual(self.collect("codex"), [])
        archive = self.home / "archived_sessions"
        archive.mkdir()
        outside.rename(archive / "old.jsonl")
        self.assertEqual([row["body"] for row in self.collect("codex")], [self.note])
        with patch.dict(os.environ, CODEX_HOME=str(self.base / "no-history")):
            self.assertEqual(self.collect("codex"), [])

    def test_bounded_events(self):
        """控制单行大小的同时容许大于文档上限的普通会话。"""
        large = event("response_item", type="function_call_output", output="a" * (1024 * 1024))
        self.session("large.jsonl", self.meta, large, message(self.note))
        self.assertEqual(len(self.collect("codex")), 1)
        with patch("kb.initialize._MAX_LINE", 2048):
            self.assertEqual(self.collect("codex"), [])
