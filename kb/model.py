"""离线双编码器检索与交叉编码精排。只加载本地已核验的 ONNX 和词表。"""

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from time import perf_counter

# 固定 Xenova 公开模型修订，两个 SHA-256 分别对应 tokenizer.json、onnx/model_quantized.onnx。
# 下载器与运行时共用一份清单。精排输出单个原始分数，不参与向量库的维数选择。
ASSETS = {
    "base": ("bge-base-zh-v1.5", 768, "71e50dc531959f9e04ebf190ea25b00261a0a186",
             "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839",
             "b665f3bba56c3119bc76ba131ebcc544d720a7408cb11581bdf354aaa0198d43"),
    "small": ("bge-small-zh-v1.5", 512, "75c43b069aac4d136ba6bc1122f995fedcfd2781",
              "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
              "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc"),
    "reranker": ("bge-reranker-base", 1, "280bcc27a84e0b898c251e06fddb25171bd9b101",
                 "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c",
                 "dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244"),
}
FILES = ("tokenizer.json", "model_quantized.onnx")
MAX_TOKENS = 384
BATCH_SIZE = 8


def _root():
    """运行时从应用目录或配置的离线目录读取，绝不调用下载器。"""
    return Path(os.getenv("KB_MODELS", Path(__file__).resolve().parent.parent / "models"))


def _verified(root, key):
    """校验完整文件再交给解析器，内容损坏时不能无声切换向量空间。"""
    folder, _, _, *digests = ASSETS[key]
    directory = root / folder
    for filename, expected in zip(FILES, digests):
        with (directory / filename).open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() != expected:
                raise ValueError(f"模型资产校验失败，{folder}/{filename}")
    return directory


class _Session:
    """一个 CPU 推理会话。短批次动态补齐，空闲时释放计算线程。"""

    def __init__(self, root, key):
        """按模型选择正确的分词器、填充符、输出名和 ONNX 输入列表。"""
        directory = _verified(root, key)
        import onnxruntime as ort
        from tokenizers import Tokenizer

        repository, self.dim, _, _, digest = ASSETS[key]
        ranking = key == "reranker"
        output = "logits" if ranking else "cls"
        self.model = f"{repository}-int8-{digest[:8]}-{output}-{MAX_TOKENS}"
        self.tokenizer = Tokenizer.from_file(str(directory / FILES[0]))
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        if ranking:
            self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        else:
            self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")

        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        # 常驻进程复用计算缓冲区，避免长文本精排反复分配临时内存。
        options.enable_cpu_mem_arena = True
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(directory / FILES[1]), options,
                                            providers=["CPUExecutionProvider"])
        self.inputs = {x.name for x in self.session.get_inputs()}
        self.output = "logits" if ranking else "last_hidden_state"

    def infer(self, texts):
        """编码文本或文本对。兼容不接受 token_type_ids 的 XLM-R 交叉编码器。"""
        import numpy as np

        rows = self.tokenizer.encode_batch(texts)
        names = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}
        inputs = {name: np.asarray([getattr(row, names[name]) for row in rows], dtype=np.int64)
                  for name in self.inputs}
        return self.session.run([self.output], inputs)[0]


class Encoder(_Session):
    """BGE 中文向量。索引和查询必须使用同一模型、分词与归一化约定。"""

    def batch(self, texts):
        """保留输入顺序，取 CLS 并做 L2 归一化。"""
        import numpy as np

        result = []
        for start in range(0, len(texts), BATCH_SIZE):
            values = self.infer(texts[start:start + BATCH_SIZE])[:, 0, :]
            norms = np.linalg.norm(values, axis=1, keepdims=True)
            if values.shape[1] != self.dim or not np.isfinite(norms).all() or (norms <= 0).any():
                raise ValueError("编码器返回无效向量")
            result.extend((values / norms).tolist())
        return result

    def __call__(self, text):
        """单条编码沿用批处理的归一化与维度检查。"""
        return self.batch([text])[0]


@lru_cache(maxsize=1)
def _encoder(mode, root):
    """常驻进程仅保留当前编码器。自动模式允许缺文件时降级，显式指定时严格加载。"""
    if mode == "hash":
        return None
    if mode == "auto":
        for key in ("base", "small"):
            if all((root / ASSETS[key][0] / name).is_file() for name in FILES):
                return Encoder(root, key)
        return None
    if mode not in ("base", "small"):
        raise ValueError("KB_ENCODER 仅支持 base、small、auto、hash")
    return Encoder(root, mode)


def encoder():
    """返回当前本地编码器，None 表示调用方应使用明确标识的词项哈希。"""
    return _encoder(os.getenv("KB_ENCODER", "base"), _root())


@lru_cache(maxsize=1)
def _ranker(mode, root):
    """按需常驻交叉编码器，与索引模型的加载相互独立。"""
    if mode == "off":
        return None
    if mode not in ("auto", "base"):
        raise ValueError("KB_RERANKER 仅支持 base、auto、off")
    if mode == "auto" and not all((root / ASSETS["reranker"][0] / name).is_file() for name in FILES):
        return None
    return _Session(root, "reranker")


def _current_ranker():
    """读取当前精排配置。"""
    return _ranker(os.getenv("KB_RERANKER", "base"), _root())


def rerank(query, texts):
    """按候选原顺序给出交叉编码原始分，越大越相关。关闭时返回 None 保留原排序。"""
    if not texts:
        return []
    ranker = _current_ranker()
    if ranker is None:
        return None
    import numpy as np

    scores = []
    for start in range(0, len(texts), BATCH_SIZE):
        pairs = [(query, text) for text in texts[start:start + BATCH_SIZE]]
        logits = ranker.infer(pairs).reshape(-1)
        if len(logits) != len(pairs) or not np.isfinite(logits).all():
            raise ValueError("精排模型返回无效分数")
        scores.extend(logits.tolist())
    return scores


def warmup():
    """只用固定合成文本预热，报告实际模型身份、维数和两阶段首次调用耗时。"""
    start = perf_counter()
    active = encoder()
    if active is not None:
        active("本地检索测试")
    split = perf_counter()
    ranker = _current_ranker()
    if ranker is not None:
        rerank("怎样检索", ["查找历史资料"])
    end = perf_counter()
    return {
        "encoder": active.model if active else None, "dim": active.dim if active else None,
        "encoder_ms": round((split - start) * 1000, 2),
        "reranker": ranker.model if ranker else None,
        "reranker_ms": round((end - split) * 1000, 2),
        "ready": active is not None and ranker is not None,
    }
