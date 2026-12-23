"""覆盖真实框架的双路融合、片段身份、单路检索和故障边界。"""

import os
import unittest
from unittest.mock import Mock, patch

from kb import llama_fusion, retrieval


def candidate(rid, keyword=None, vector=None, offset=0):
    """合成同文异源的候选，以便发现按正文去重导致的证据丢失。"""
    return dict(id=rid, body="同一句话", keyword_rank=keyword, vector_rank=vector,
                offset=offset, end_offset=offset + 4, weight_part=1.0 if keyword else None)


class FusionTests(unittest.TestCase):
    """只有排序框架失效才回退，数据库和范围错误应原样上报。"""

    def test_two_routes_select_the_correct_excerpt(self):
        """双路共同命中的片段超过两路各自第一名，同一修订只占一个名额。"""
        rows = [
            candidate(10, 1), candidate(10, 2, 2, offset=244), candidate(20, vector=1),
            candidate(30, 30), candidate(40, vector=30),
        ]
        with patch.object(llama_fusion.MockLLM, "complete", side_effect=AssertionError("禁止生成查询")):
            hits = llama_fusion.fuse(rows, 3)
        self.assertEqual([r["id"] for r in hits], [10, 20, 30])
        self.assertEqual((hits[0]["offset"], hits[0]["end_offset"]), (244, 248))
        self.assertGreater(hits[0]["score"], hits[1]["score"])
        self.assertNotIn("weight_part", hits[0])
        self.assertTrue(all("score" not in row for row in rows))

    def test_same_text_is_not_an_identity(self):
        """只有一路命中时保留同文不同修订，空集绝不扩展查询。"""
        for kw, vec in ((1, None), (None, 1), (1, 1)):
            hits = llama_fusion.fuse([candidate(i, kw, vec) for i in (37, 36)], 5)
            self.assertEqual([r["id"] for r in hits], [37, 36])
        self.assertEqual(llama_fusion.fuse([], 3), [])

    def test_relative_weights_keep_rank_and_coverage(self):
        """末位分数仍有贡献。覆盖部分查询词的证据不会被拉高为满分。"""
        rows = [candidate(1, 1), candidate(2, 2, 1), candidate(3, 3, 2)]
        rows[0]["weight_part"] = 0.25
        hits = llama_fusion.fuse(rows, 3)
        self.assertEqual([r["id"] for r in hits], [2, 3, 1])
        self.assertAlmostEqual(hits[0]["score"], 1 / 12 + 1 / 11)
        self.assertAlmostEqual(hits[1]["score"], 1 / 13 + 1 / 12)
        self.assertAlmostEqual(hits[2]["score"], 0.25 / 11)
        for hit in llama_fusion.fuse([candidate(7, 1, 1), candidate(6, 1, 1)], 2):
            self.assertAlmostEqual(hit["score"], 2 / 11)

    def test_no_full_text_in_framework(self):
        """第三方节点仅持有不透明坐标，避免携带证据内容和路径。"""
        hits = llama_fusion.RankedChannel({"4:244": 0.5}).retrieve("local")
        self.assertEqual(hits[0].node.get_content(), "4:244")
        self.assertEqual(hits[0].node.metadata, {})

    def test_single_channel(self):
        """显式选择向量或关键词时，不初始化融合器。"""
        with patch.object(retrieval, "_fusion") as loader:
            for mode in ("keyword", "vector"):
                db = Mock()
                db.execute.return_value.fetchall.return_value = []
                self.assertEqual(retrieval.search(db, "demo", "重复投递", mode=mode), [])
            loader.assert_not_called()

    def test_database_failure_is_visible(self):
        """查询失败不能被解释为框架错误或查无结果。"""
        db = Mock()
        db.execute.side_effect = RuntimeError("SQL error")
        with patch.dict(os.environ, KB_FUSION="llamaindex"):
            with self.assertRaisesRegex(RuntimeError, "SQL error"):
                retrieval.search(db, "demo", "重复投递")
        db.execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
