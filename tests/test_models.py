"""离线模型回归，基础模式不要求模型文件，真实推理只使用已核验的本机资产。"""

import json
import math
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from kb import model


def installed(key):
    """没有选装的权重允许跳过，存在但损坏的文件不能跳过。"""
    return all((model._root() / model.ASSETS[key][0] / name).is_file() for name in model.FILES)


class ModelTests(unittest.TestCase):
    """覆盖显式模型、自动选择、禁用和不可信资产。"""

    @patch.dict(os.environ, KB_ENCODER="hash", KB_RERANKER="off")
    def test_no_models(self):
        """禁用时不访问权重，不构造虚假的语义分数。"""
        with patch.object(model, "_verified", side_effect=AssertionError):
            self.assertIsNone(model.encoder())
            self.assertIsNone(model.rerank("查询", ["资料"]))
            self.assertFalse(model.warmup()["ready"])

    @patch.dict(os.environ, KB_ENCODER="auto", KB_RERANKER="auto")
    def test_missing_auto(self):
        """自动模式在纯离线空目录退回基础检索，显式配置则报告缺失。"""
        with patch.dict(os.environ, KB_MODELS=str(Path(__file__) / "absent")):
            self.assertIsNone(model.encoder())
            self.assertIsNone(model.rerank("检索", ["记忆"]))
            with patch.dict(os.environ, KB_ENCODER="base", KB_RERANKER="base"):
                with self.assertRaises(OSError):
                    model.encoder()
                with self.assertRaises(OSError):
                    model.rerank("检索", ["记忆"])

    @patch.dict(os.environ, KB_ENCODER="wrong", KB_RERANKER="wrong")
    def test_unknown_mode(self):
        """拼错配置不能静默改用其他模型。"""
        with self.assertRaises(ValueError):
            model.encoder()
        with self.assertRaises(ValueError):
            model.rerank("检索", ["资料"])

    @unittest.skipUnless(installed("small"), "未安装 512 维对照模型")
    @patch.dict(os.environ, KB_ENCODER="small")
    def test_small_and_bad_checksum(self):
        """对照组身份与输出维数正确，哈希不匹配时拒绝加载。"""
        small = model.encoder()
        self.assertEqual(small.dim, 512)
        self.assertEqual(len(small("单条记忆")), 512)
        self.assertIn("small", small.model)
        broken = (*model.ASSETS["small"][:3], "0" * 64, model.ASSETS["small"][4])
        with patch.dict(model.ASSETS, small=broken), self.assertRaises(ValueError):
            model._verified(model._root(), "small")

    @unittest.skipUnless(installed("base"), "未安装 768 维完整模型")
    @patch.dict(os.environ, KB_ENCODER="base")
    def test_encoder_batch(self):
        """跨批次测试中文与英文，变长输入仍保持次序、形状和单位长度。"""
        active = model.encoder()
        self.assertIs(active, model.encoder())
        self.assertEqual(active.dim, 768)
        self.assertEqual(active.batch([]), [])
        docs = ["history revision", "数据库", "索引" * 200] + ["审批记录"] * 6
        vectors = active.batch(docs)
        self.assertEqual(len(vectors), len(docs))
        for v in vectors:
            self.assertEqual(len(v), 768)
            self.assertAlmostEqual(math.hypot(*v), 1.0, places=5)
        probe = active(docs[0])
        self.assertGreater(math.sumprod(probe, vectors[0]), math.sumprod(probe, vectors[-1]))

    @unittest.skipUnless(installed("reranker"), "未安装交叉编码器")
    @patch.dict(os.environ, KB_RERANKER="base")
    def test_pairwise_logits(self):
        """同一批先负后正，确认交叉编码器的原始分数方向。"""
        self.assertEqual(model.rerank("重试", []), [])
        scores = model.rerank("数据库连接失败如何重试", [
            "太阳系的行星有不同的公转周期。", "连接数据库失败时，按指数退避重试三次。"])
        self.assertEqual(len(scores), 2)
        self.assertTrue(all(map(math.isfinite, scores)))
        self.assertGreater(scores[1], scores[0])

    @unittest.skipUnless(installed("base") and installed("reranker"), "需两阶段模型")
    @patch.dict(os.environ, KB_ENCODER="auto", KB_RERANKER="auto")
    def test_warmup(self):
        """安装完整资产时自动选择完整模型，预热结果可直接序列化。"""
        info = json.loads(json.dumps(model.warmup()))
        self.assertTrue(info["ready"])
        self.assertEqual(info["dim"], 768)
        self.assertIn("reranker", info["reranker"])


if __name__ == "__main__":
    unittest.main()
