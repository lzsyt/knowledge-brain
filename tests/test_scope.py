"""用临时目录模拟多机盘符、多项目、多根目录及嵌套登记，不加载用户项目。"""

import json
from pathlib import Path
import tempfile
import unittest

from kb.scope import binding, catalog, owner


class ScopeTests(unittest.TestCase):
    def setUp(self):
        """合成六个项目、十八处根，子项目位于另一项目内。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.file = self.base / "projects.json"
        roots = [
            ["java", "output/course", "tools/course"],
            ["lab", "lab/doc", "output/lab"],
            ["mnt/e/code/学习系统"],
            ["mnt/e/code/模拟", "mnt/d/code/仿真"],
            ["tools", "skills", "hooks", "docs/one", "docs/two", "docs/three", "docs/four", "output/platform"],
            ["sample"],
        ]
        self.roots = {f"p{i}": [str(self.base / p) for p in group] for i, group in enumerate(roots)}
        for group in self.roots.values():
            for root in group:
                Path(root).mkdir(parents=True, exist_ok=True)
        self.write(self.roots)

    def write(self, roots):
        """按登记格式写入合成清单。"""
        rows = [{"id": key, "roots": values} for key, values in roots.items()]
        self.file.write_text(json.dumps({"schema_version": 1, "projects": rows}))

    def test_all_bindings(self):
        """子根优先，且选回同一项目内最具体的根，中文路径和多个 WSL 盘符都保留。"""
        roots = catalog(self.file)
        self.assertEqual(roots, self.roots)
        self.assertEqual(sum(len(group) for group in roots.values()), 18)
        for project, group in roots.items():
            for root in group:
                (Path(root) / "src").mkdir()
                self.assertEqual(binding(roots, Path(root) / "src"), (project, root))
        self.assertEqual(owner(roots, self.base / "tools/course"), "p0")
        self.assertEqual(owner(roots, self.base / "tools"), "p4")

    def test_unknown(self):
        """相似目录前缀和未知、相对、已消失路径都不产生默认归属。"""
        peer = self.base / "tools-copy"
        peer.mkdir()
        for target in [peer, self.base, None, "tools", self.base / "tools/course/..",
                       self.base / "tools/missing"]:
            self.assertIsNone(owner(self.roots, target))

    def test_offline(self):
        """无关挂载失效不会阻挡当前项目，整份导入必须报告不可用。"""
        Path(self.roots["p2"][0]).rmdir()
        with self.assertRaises(ValueError):
            catalog(self.file)
        here = self.base / "tools/course"
        self.assertEqual(owner(self.roots, here), "p0")
        self.assertEqual(owner(catalog(self.file, cwd=here), here), "p0")

    def test_duplicates(self):
        """重复项目 ID、同一路径不同项目和重复 JSON 字段均拒绝。"""
        here = self.base / "tools"
        ambiguous = {**self.roots, "other": [str(here) + "/."]}
        self.assertIsNone(binding(ambiguous, here))
        self.write(ambiguous)
        with self.assertRaises(ValueError):
            catalog(self.file)
        row = {"id": "p0", "roots": [str(here)]}
        self.file.write_text(json.dumps({"projects": [row, row]}))
        with self.assertRaises(ValueError):
            catalog(self.file)
        self.file.write_text('{"projects": [], "projects": []}')
        with self.assertRaises(ValueError):
            catalog(self.file)

    def test_invalid(self):
        """根目录和清单格式必须明确。"""
        for invalid in [[], ["."], ["/"], [""], [str(self.file)], str(self.base), [False]]:
            self.write({"alpha": invalid})
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                catalog(self.file)
        self.write({"invalid id": [str(self.base)]})
        with self.assertRaises(ValueError):
            catalog(self.file)

    def test_links(self):
        """项目根、目标目录或登记文件上的链接均不得用于授权。"""
        here = self.base / "tools/course"
        here.rmdir()
        here.symlink_to(self.base / "sample")
        with self.assertRaises(ValueError):
            catalog(self.file)
        self.assertIsNone(owner(self.roots, here))
        self.assertIsNone(owner(self.roots, here.parent / "course"))
        copy = self.base / "copy"
        copy.symlink_to(self.file)
        with self.assertRaises(ValueError):
            catalog(copy)
        copy.unlink()
        copy.hardlink_to(self.file)
        with self.assertRaises(ValueError):
            catalog(copy)
