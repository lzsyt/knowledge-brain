"""检索模块的离线单测。数据库排序、向量距离和过滤由集成测试覆盖。"""

import math
import unittest
from unittest.mock import Mock

from kb import retrieval


class RetrievalTests(unittest.TestCase):
    """固定分词语义和失败边界，避免无效请求扩大检索范围。"""

    def test_short_chinese(self):
        """自然提问与连续正文均可找到二字短词。"""
        self.assertEqual(retrieval.tokens('请问如何配准？'), ['配准'])
        self.assertIn('配准', retrieval.tokens('图像配准算法'))
        self.assertIn('过期', retrieval.tokens('知识过期以后如何处理'))

    def test_code_tokens(self):
        """保留英文标识，兼顾驼峰、下划线、路径和全角输入。"""
        terms = retrieval.tokens('HTTPClient.parseRequest cache_key ＰＧＳＱＬ src/core/file.py')
        self.assertTrue({'httpclient', 'http', 'client', 'cachekey', 'key', 'pgsql',
                         'core', 'file', 'parserequest', 'request'}.issubset(terms))

    def test_independent_of_python_hash(self):
        """无网络特征归一化，同一组词项在同等词频下有相同向量。"""
        vec = retrieval.hash_vector('cache Redis 缓存')
        self.assertEqual(len(vec), 512)
        self.assertAlmostEqual(math.hypot(*vec), 1)
        self.assertEqual(vec, retrieval.hash_vector('缓存 REDIS Cache'))
        self.assertIsNone(retrieval.hash_vector('...'))

    def test_no_terms(self):
        """全是符号或问句套词时不查询，不把空查询当成通配。"""
        db = Mock()
        self.assertEqual(retrieval.search(db, 'demo', '请问为什么？ | !:*()'), [])
        db.execute.assert_not_called()

    def test_invalid_scope(self):
        """项目、历史标志和条数不隐式转换。"""
        db = Mock()
        for opts in ({'include_history': 'false'}, {'limit': True}, {'mode': 'unknown'},
                     {'limit': 0}, {'limit': 101}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                retrieval.search(db, 'demo', '索引', **opts)
        with self.assertRaises(ValueError):
            retrieval.search(db, ' ', '索引')
        db.execute.assert_not_called()

    def test_bad_vectors(self):
        """错误编码器必须可见，防止失效向量或不同模型结果混用。"""
        db = Mock()
        for model, values in [
            ('sample', [0.1] * 511),
            ('sample', [0.0] * 512),
            ('sample', [math.nan] * 512),
            ('sample', [math.inf] * 512),
            (retrieval.HASH_MODEL, [0.1] * 512),
            ('', [0.1] * 512),
        ]:
            encode = Mock(model=model, return_value=values)
            with self.assertRaises(ValueError):
                retrieval.search(db, 'demo', '缓存', encode=encode)
        db.execute.assert_not_called()

    def test_keyword_works_without_encoder(self):
        """关键词降级时编码器不得被调用，用户输入只能作为绑定参数。"""
        db = Mock()
        db.execute.return_value.fetchall.return_value = []
        encode = Mock(side_effect=RuntimeError('offline'))
        question = "缓存 ' | !:* () & 订单"
        self.assertEqual(retrieval.search(db, 'demo', question, mode='keyword', encode=encode), [])
        encode.assert_not_called()
        sql, _ = db.execute.call_args.args
        self.assertNotIn(question, sql)

    def test_stale_index_is_rejected(self):
        """原文校验未匹配时由调用方回滚事务。"""
        db = Mock()
        db.execute.return_value.rowcount = 0
        with self.assertRaises(ValueError):
            retrieval.index_revision(db, dict(id=1, project='demo', title='算法', body='降级方案'))


if __name__ == '__main__':
    unittest.main()
