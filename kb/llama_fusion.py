"""只处理 PostgreSQL 已过滤的片段编号和两路名次，不创建索引或调用生成模型。"""

from llama_index.core import __version__
from llama_index.core.llms import MockLLM
from llama_index.core.retrievers import BaseRetriever, QueryFusionRetriever
from llama_index.core.retrievers.fusion_retriever import FUSION_MODES
from llama_index.core.schema import NodeWithScore, TextNode


class RankedChannel(BaseRetriever):
    """读取当前请求的一路候选。节点以修订和片段坐标标识，相同正文不会误合并。"""

    def __init__(self, scores):
        """仅保存单次查询的局部名次分，不在并发项目之间共享候选。"""
        super().__init__()
        self.scores = scores
        # 框架对每一路做最小最大值归一化。同分时正分会统一变成 1。
        # 用实际分差做权重，防止微小差异被放大，也保留查询词覆盖率的影响。
        low, high = min(scores.values()), max(scores.values())
        self.base = low if low != high else 0.0
        self.weight = high - self.base

    def _retrieve(self, query_bundle):
        """两路输入已经由同一条 SQL 按用户查询产生，框架只需编号和得分。"""
        return [
            NodeWithScore(node=TextNode(id_=key, text=key), score=score)
            for key, score in self.scores.items()
        ]


def fuse(candidates, limit):
    """由 LlamaIndex 对两路倒数名次分做归一化、加权、合并和排序，最后按修订保留最佳证据。"""
    if not candidates:
        return []
    rows, words, vectors = {}, {}, {}
    for row in candidates:
        key = f'{row["id"]}:{row["offset"]}'
        rows[key] = row
        # 对同一批真实候选打分。未命中某一路时给该路零分，避免抹去末位命中的贡献。
        kw, vec = row["keyword_rank"], row["vector_rank"]
        words[key] = row["weight_part"] / (10 + kw) if kw is not None else 0.0
        vectors[key] = 1.0 / (10 + vec) if vec is not None else 0.0

    channels = [RankedChannel(scores) for scores in (words, vectors) if any(scores.values())]
    weights = [channel.weight for channel in channels]
    scale, base = sum(weights), sum(channel.base for channel in channels)
    # 只查询一次，显式传入本地占位模型阻止框架解析默认云端模型。不会生成改写。
    retriever = QueryFusionRetriever(
        channels,
        mode=FUSION_MODES.RELATIVE_SCORE,
        retriever_weights=weights,
        num_queries=1, use_async=False, llm=MockLLM(), similarity_top_k=len(rows),
    )
    # PostgreSQL 已经处理原问题。回调也不接收提问、文档正文、路径和凭据。
    ranked = retriever.retrieve("local")
    if len(ranked) != len(rows):
        raise ValueError("融合后的片段数量不一致")
    best = {}
    for hit in ranked:
        item = rows[hit.node.node_id]
        if item["id"] not in best:
            # 还原为 4.1 倒数名次分的量纲，保持后续精排判定与旧版一致。
            record = dict(item, score=base + scale * hit.score)
            del record["weight_part"]
            best[item["id"]] = record
            if len(best) == limit:
                break
    return list(best.values())
