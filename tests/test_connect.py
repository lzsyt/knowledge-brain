"""以临时用户目录和合成事件验证接入与撤销，不启动真实客户端。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import yaml

from kb import automatic, connect


class ConnectTests(unittest.TestCase):
    """隔离 WSL 和模拟 Windows 用户目录，禁止回落到真实配置。"""

    def setUp(self):
        """每个用例使用全新的用户目录。"""
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.home = Path(box.name).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), WSL_DISTRO_NAME="Ubuntu-24.04"))

    def test_windows_home(self):
        """只信任固定系统程序查询的当前用户，拒绝网络共享、相对路径和回退。"""
        with patch("subprocess.check_output", return_value=b"C:\\Users\\Test User\r\n") as get:
            self.assertEqual(connect._windows_home(), Path("/mnt/c/Users/Test User"))
            self.assertTrue(get.call_args.args[0][0].startswith("/mnt/c/Windows/System32/"))
            for invalid in (b"", b"C:\\", b"\\\\server\\share\\dir", b"C:\\Users\\..\\dir", b"../dir"):
                get.return_value = invalid
                with self.assertRaises(ValueError):
                    connect._windows_home()

    def test_native_windows_root(self):
        """仅本地盘符映射可用于原生助手，Linux 目录可撤销旧绑定但不能新增。"""
        root = str(self.home)
        entry = SimpleNamespace(project="test", root=root)
        with patch.object(automatic, "_management_db") as opened, \
                patch.object(automatic.database, "roots", return_value={"test": [root]}), \
                patch.object(connect, "configure") as change, patch.object(connect, "installed", return_value=True):
            db = opened.return_value.__enter__.return_value
            stats = {"queued": 0, "failed": 0, "pending": 0, "archive_enabled": True}
            db.execute.return_value.fetchone.side_effect = [{"bound": True}, stats, {"bound": True}, None, stats]
            with self.assertRaisesRegex(ValueError, "Windows 原生"):
                automatic.settings(entry, "codex", "windows", "enable")
            state = automatic.settings(entry, "codex", "windows", "status")
            self.assertTrue(state["enabled"])
            self.assertIn("Windows 原生", state["unavailable"])
            change.assert_not_called()
            result = automatic.settings(entry, "codex", "windows", "disable")
            self.assertFalse(result["enabled"])
            change.assert_called_once_with("codex", "windows", False)
        with patch.object(automatic.scope, "binding", return_value=("test", "/mnt/d/app")):
            self.assertFalse(automatic._unavailable({}, "test", "/mnt/d/app", "windows"))
            self.assertIn("Windows 原生", automatic._unavailable({}, "test", "/mnt/data", "windows"))

    def test_missing_directory_management(self):
        """失效根允许管理但禁止越项目、重新开启以及只读会话写入。"""
        root = str(self.home / "moved")
        target = SimpleNamespace(project="test", root=root)
        db = MagicMock()
        with patch.object(automatic.database, "connect") as opened, \
                patch.object(automatic.database, "roots", return_value={"test": [root]}), \
                patch.object(automatic, "projects", return_value={"projects": []}):
            opened.return_value.__enter__.return_value = db
            db.execute.return_value.fetchone.return_value = None
            with self.assertRaisesRegex(ValueError, "未绑定"):
                automatic.archive(target, False)
            self.assertEqual(db.execute.call_args.args[1], ("test", root))
            db.execute.return_value.fetchone.return_value = {"bound": True}
            db.execute.return_value.fetchall.return_value = [{"root": root, "target": "wsl"}]
            with self.assertRaisesRegex(ValueError, "目录不存在"):
                automatic.archive(target, True)
            db.execute.return_value.fetchall.return_value = []
            with self.assertRaisesRegex(ValueError, "目录不存在"):
                automatic.archive(target, True)
            Path(root).mkdir()
            automatic.archive(target, True)
            db.execute.assert_called_with("UPDATE kb_project SET archive_enabled=%s WHERE project=%s",
                                          (True, "test"))
            automatic.archive(target, False)
            db.execute.assert_called_with("DELETE FROM auto_turn WHERE project=%s", ("test",))
            target.readonly = True
            with self.assertRaisesRegex(ValueError, "只读"):
                automatic.archive(target, False)

    def test_client_merge(self):
        """两种操作系统和两个钩子客户端均只新增自己的条目，撤销保留其他项目。"""
        prior = {"type": "command", "command": "/usr/bin/true"}
        original = {"custom": "保留", "hooks": {"UserPromptSubmit": [{"hooks": [prior]}]}}
        with patch.object(connect, "_windows_home", return_value=self.home):
            for target in ("wsl", "windows"):
                for client in ("codex", "claude"):
                    path = self.home / connect._FILES[client]
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(json.dumps(original))
                    self.assertTrue(connect.configure(client, target, True)["changed"])
                    self.assertTrue(connect.installed(client, target))
                    self.assertFalse(connect.configure(client, target, True)["changed"])
                    hooks = json.loads(path.read_text())["hooks"]
                    self.assertEqual(hooks["UserPromptSubmit"][0]["hooks"], [prior])
                    self.assertEqual(hooks["UserPromptSubmit"][1], hooks["Stop"][0])
                    command = hooks["Stop"][0]["hooks"][0]["command"]
                    self.assertTrue(command.endswith(f"/full event {client} {target}"))
                    self.assertEqual("wsl.exe -d Ubuntu-24.04 --exec" in command, target == "windows")
                    self.assertTrue(connect.configure(client, target, False)["changed"])
                    self.assertFalse(connect.installed(client, target))
                    self.assertFalse(connect.configure(client, target, False)["changed"])
                    self.assertEqual(json.loads(path.read_text()), original)

    def test_initial_and_conflict(self):
        """从空目录开始，损坏的 JSON、重复键及他人修改的接入项不能被静默覆盖。"""
        client = "codex", "wsl"
        path = self.home / connect._FILES["codex"]
        self.assertFalse(connect.installed(*client))
        self.assertFalse(connect.configure(*client, False)["changed"])
        self.assertFalse(path.parent.exists())
        self.assertTrue(connect.configure(*client, True)["installed"])
        data = json.loads(path.read_text())
        data["hooks"]["Stop"][0]["hooks"][0]["timeout"] = 8
        for raw in (json.dumps(data), "{", '{"hooks":{},"hooks":{}}', '{"hooks":{"Stop":{}}}'):
            path.write_text(raw)
            self.assertFalse(connect.installed(*client))
            for action in (True, False):
                with self.assertRaises(ValueError):
                    connect.configure(*client, action)
                self.assertEqual(path.read_text(), raw)
        with self.assertRaises(ValueError):
            connect.configure("../codex", "wsl", True)
        with patch.dict(os.environ, WSL_DISTRO_NAME="Ubuntu && exit"):
            with self.assertRaises(ValueError):
                connect.configure("codex", "windows", True)

    def test_paths(self):
        """拒绝目录链接、文件链接和多硬链接，保留并发编辑。"""
        path = self.home / connect._FILES["claude"]
        other = self.home / "elsewhere"
        other.mkdir()
        path.parent.symlink_to(other)
        with self.assertRaises(ValueError):
            connect.configure("claude", "wsl", True)
        path.parent.unlink()
        path.parent.mkdir()
        src = other / "settings.json"
        src.write_text("{}")
        path.symlink_to(src)
        with self.assertRaises((ValueError, OSError)):
            connect.configure("claude", "wsl", True)
        path.unlink()
        path.hardlink_to(src)
        with self.assertRaises(ValueError):
            connect.configure("claude", "wsl", True)
        self.assertEqual(src.read_text(), "{}")
        path.unlink()
        path.write_text('{"user":true}')
        with self.assertRaises(ValueError):
            connect._replace(path, b"{}", b"unexpected")
        self.assertEqual(path.read_text(), '{"user":true}')

    def test_dsh_patch(self):
        """保留 YAML 注释、换行符和原有插件配置，重复接入不生成冗余项。"""
        path = self.home / connect._FILES["dsh"]
        path.parent.mkdir()
        plugin = path.parent / connect._PLUGIN
        with patch.object(connect, "_windows_home", return_value=self.home):
            for target in ("wsl", "windows"):
                for raw in (b"", b"[]\n", b"# comment\r\n- id: foo\r\n", b'[{"id":"x"}]'):
                    path.write_bytes(raw)
                    self.assertTrue(connect.configure("dsh", target, True)["changed"])
                    self.assertTrue(connect.installed("dsh", target))
                    self.assertFalse(connect.configure("dsh", target, True)["changed"])
                    entry = yaml.safe_load(path.read_bytes())[0]["insert"][0]
                    self.assertEqual(entry["config"]["command"][-3:], ["event", "dsh", target])
                    self.assertEqual(plugin.exists(), target == "windows")
                    self.assertTrue(connect.configure("dsh", target, False)["changed"])
                    self.assertFalse(connect.installed("dsh", target))
                    self.assertEqual(path.read_bytes(), raw or b"[]\n")
                    self.assertFalse(plugin.exists())
            plugin.write_bytes(b"user script")
            with self.assertRaises(ValueError):
                connect.configure("dsh", "windows", True)
            self.assertEqual(plugin.read_bytes(), b"user script")
            for raw in (b"not-a-list", b"- id: knowledge-brain-memory", b"["):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    connect.configure("dsh", "wsl", True)
                self.assertEqual(raw, path.read_bytes())

    @unittest.skipUnless(shutil.which("node"), "未安装 Node，跳过独立的 DSH 事件适配测试")
    def test_dsh_events(self):
        """模拟 Cordis 事件和本机入口，验证真实发言、来源隔离、提交时机及上下文注入。"""
        script = r"""
import assert from 'node:assert/strict';
import { apply } from './tools/dsh.mjs';
const fake = process.argv[1];
const handlers = {};
apply({ on: (event, fn) => { handlers[event] = fn; } }, { command: [fake] });
const session = { header: { id: 'test-session', cwd: '/example' } };
const user = { source: { kind: 'user' }, content: [{type: 'text', text: '问题'}] };
const message = { content: [{type: 'reasoning', text: 'hidden'}, {type: 'text', text: '回复'}] };
const batch = { kind: 'enter', messages: [user, { ...user, source: { kind: 'injected' } }] };
const step = handlers['agent/pre-step'];
const append = (type, data) => handlers['session/event'](session, { type, data });
const args = { agent: {session}, turn: 2 };
const out = await step(args, async () => batch);
assert.equal(out.messages.length, 3);
assert.equal(out.messages[2].content[0].text, 'read(4)');
const inject = { kind: 'enter', messages: [out.messages[2]] };
assert.equal(await step(args, async () => inject), inject);
append('assistant/message', {turn: 2, message});
append('turn/end', {turn: 2, reason: {kind:'completed'}});
append('turn/end', {turn: 2, reason: {kind:'completed'}});
await step({ ...args, turn: 3 }, async () => batch);
append('assistant/message', {turn: 3, message});
append('turn/end', {turn: 3, reason: {kind:'aborted'}});
// 同一会话切换目录时，先取消旧目录尚未配对的内容，不能提交新目录的回答。
const moved = { ...args, agent: { session, ctx: { get: () => ({ get: () => '/second' }) } }, turn: 4 };
await step(moved, async () => batch);
append('working-directory/change', {cwd:'/third'});
append('assistant/message', {turn: 4, message});
append('turn/end', {turn: 4, reason: {kind:'completed'}});
session.header.origin = 'subagent';
assert.equal(await step(args, async () => batch), batch);
"""
        launch = self.home / "host"
        launch.write_text("#!/usr/bin/env python3\n"
                          "import json, sys, pathlib\n"
                          "with pathlib.Path(__file__).with_name('events').open('a') as out:\n"
                          "    print(json.dumps(json.load(sys.stdin)), file=out)\n"
                          "print(json.dumps({'hookSpecificOutput':{'additionalContext':'read(4)'}}))\n")
        launch.chmod(0o700)
        subprocess.run(["node", "--input-type=module", "-e", script, str(launch)],
                       check=True, timeout=15, cwd=connect._ROOT)
        events = [json.loads(s) for s in (self.home / "events").read_text().splitlines()]
        self.assertEqual([e.get("prompt") for e in events if "prompt" in e], ["问题"] * 3)
        self.assertCountEqual([e for e in events if e["hook_event_name"] == "Stop"], [
            dict(hook_event_name="Stop", cwd="/example", session_id="test-session",
                 turn_id="2", last_assistant_message="回复"),
            dict(hook_event_name="Stop", cwd="/second", session_id="test-session",
                 turn_id="4", last_assistant_message="")])
