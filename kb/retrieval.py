"""按项目检索工程记忆。全文与向量共用一次 PostgreSQL 查询快照。"""

import hashlib
import json
import math
import os
import re
import unicodedata
from collections import Counter

CATEGORIES = ("all", "workflow", "document", "candidate")
DIM = 512
HASH_MODEL = 'hash-zh-en-v1'
_CJK = r'\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002FA1F'
_WORD = re.compile(fr'[{_CJK}]+|[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)*')
_CAMEL = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])')
_FILLER = re.compile(r'为什么|怎么样|是什么|怎么|什么|如何|能否|请问|是否|我们|当时|之前|可以|这个|那个')
_STOP = set('the and for of to in a is are do did we our how what why was were should can'.split())


def tokens(text):
    """中文按相邻双字切分，代码保留完整标识并拆出驼峰、下划线和路径片段。"""
    text = unicodedata.normalize('NFKC', text)
    out = []
    for word in _WORD.findall(_FILLER.sub(' ', text)):
        if not word.isascii():
            out.extend(word[i:i + 2] for i in range(len(word) - 1))
            continue
        parts = re.split(r'[._:/-]', word)
        terms = [''.join(parts)]
        for part in parts:
            terms.append(part)
            terms.extend(_CAMEL.split(part))
        for term in dict.fromkeys(t.lower() for t in terms):
            if 2 <= len(term) <= 120 and term not in _STOP:
                out.append(term)
    return out


def hash_vector(text):
    """无模型时做稳定的词项特征哈希。这只衡量字面重合，不代表神经语义。"""
    values = [0.0] * DIM
    for term, count in Counter(tokens(text)).items():
        code = int.from_bytes(hashlib.blake2s(term.encode(), digest_size=4).digest(), 'big')
        weight = 1.0 + math.log(count)
        values[code % DIM] += weight if code & DIM else -weight
    norm = math.hypot(*values)
    if norm == 0:
        return None
    return [v / norm for v in values]


class EncodingError(ValueError):
    """模型返回无效内容或调用失败，允许混合检索退回词法路径。"""


def _embedding(text, encode):
    """向量空间按模型标识隔离。错误编码显式抛出，由上层决定是否退回关键词。"""
    if encode is None:
        model = HASH_MODEL
        values = hash_vector(text)
        if values is None:
            return model, None
    else:
        model = getattr(encode, 'model', None)
        if not isinstance(model, str) or not model.strip() or model == HASH_MODEL:
            raise ValueError('需要独立的模型标识')
        try:
            values = [float(v) for v in encode(text)]
        except Exception as exc:
            raise EncodingError('向量推理失败') from exc
    return model, _norm_vector(values, getattr(encode, 'dim', DIM))


def _norm_vector(values, dim):
    """拒绝错误维度、非有限和零向量，避免静默污染相似度计算。"""
    values = [float(v) for v in values]
    if len(values) != dim or not all(math.isfinite(v) for v in values):
        raise EncodingError('向量维度或数值无效')
    norm = math.hypot(*values)
    if not norm or not math.isfinite(norm):
        raise EncodingError('向量长度无效')
    return json.dumps([v / norm for v in values], separators=(',', ':'))


def spans(body):
    """按 Python 字符坐标切片，保留交叠，正文只在事实表保存一次。"""
    start = 0
    while start < len(body):
        end = min(len(body), start + 300)
        if end < len(body):
            cut = max(body.rfind(c, start + 210, end) for c in "\n。！？")
            if cut != -1:
                end = cut + 1
        yield start, end
        if end == len(body):
            break
        start = end - 56


def index_revision(conn, row, encode=None):
    """同一事务内刷新全部片段。相同文本只推理一次，不跨文档缓存原文。"""
    title, body = row["title"], row["body"]
    # 避免将长正文写入 SQL 诊断，分别核实归属和内容。
    cur = conn.execute("SELECT title, body FROM memory_revision WHERE id=%s AND project=%s",
                       (row["id"], row["project"]))
    if cur.rowcount != 1 or cur.fetchone() != {"title": title, "body": body}:
        raise ValueError("索引与原始修订不符")
    parts = [(start, end, body[start:end]) for start,end in spans(body)]
    distinct = list(dict.fromkeys(text for _,_,text in parts))
    inputs = [title[:64] + "\n" + snippet for snippet in distinct]
    if encode and hasattr(encode, "batch"):
        vectors = encode.batch(inputs)
        if len(vectors) != len(inputs):
            raise EncodingError("返回片段数量不匹配")
        encoded = {k: (encode.model, _norm_vector(v, encode.dim)) for k,v in zip(distinct, vectors)}
    else:
        encoded = {k: _embedding(src, encode) for k, src in zip(distinct, inputs)}
    conn.execute("DELETE FROM search_chunk WHERE revision_id=%s AND project=%s",
                 (row["id"], row["project"]))
    fields = []
    for part, (start, end, snippet) in enumerate(parts):
        model, vector = encoded[snippet]
        fields.append((row["id"], row["project"], part, start, end, snippet,
                       " ".join(tokens(title)), " ".join(tokens(snippet)), vector, model))
    with conn.cursor() as writer:
        writer.executemany("""
            INSERT INTO search_chunk(revision_id,project,part,start_at,end_at,snippet,lex,embedding,model)
            VALUES (%s,%s,%s,%s,%s,%s,
              setweight(to_tsvector('simple',%s),'A') || to_tsvector('simple',%s),%s::vector,%s)
        """, fields)


def category(kind):
    """按资料来源分组，其余知识仍保留原来的 decision、lesson 等类型。"""
    return kind if kind in ("workflow", "document") else "candidate"


def rerank_reason(query, rows):
    """有竞争的命中才送交叉编码器，强词法匹配或语义领先明显时直接用初排。"""
    if len(rows) < 2:
        return "single_or_empty"
    first = rows[0]
    cosine = first.get("cosine") or 0.0
    runner_up = max((r.get("cosine") or 0.0) for r in rows[1:])
    if cosine >= 0.63 and cosine - runner_up >= 0.045:
        return "semantic_lead"
    terms = set(tokens(query))
    if terms and first.get("keyword_rank") == 1:
        covered = terms.intersection(tokens(first["title"]+" "+first["body"]))
        if len(covered) >= 0.7 * len(terms) and first["score"] >= 1.20 * rows[1]["score"]:
            return "lexical_lead"
    return "competitive"


def excerpt(terms, row):
    """仅缩短交叉编码器输入。选词项覆盖最多的窗口，返回给调用者的定位和片段保持不变。"""
    body = row["body"]
    if len(body) > 108:
        starts = list(range(0, len(body) - 108, 54)) + [len(body) - 108]
        best = max(starts, key=lambda i: len(terms.intersection(tokens(body[i:i + 108]))))
        body = body[best:best + 108]
    return row["title"][:48]+" "+body


# 项目与状态先过滤，词法、语义分别按片段召回。先在修订内选证据，再做跨修订排名。
# 避免召回大量重复段落挤掉其他文档，也不把距离值跨向量空间比较。
_CHANNELS = """
WITH q AS (
    SELECT to_tsquery('simple', %s) AS terms, %s::vector AS vec, %s::text[] AS parts
), visible AS NOT MATERIALIZED (
    SELECT c.*
      FROM search_chunk c JOIN memory_revision m ON m.id = c.revision_id
     WHERE c.project = %s AND m.project = %s AND m.state = ANY(%s::text[])
       AND (%s OR coalesce(m.evidence->>'state','') NOT IN ('superseded','rejected','retired'))
       AND (%s::text='all' OR (CASE WHEN m.kind IN ('workflow','document')
                                THEN m.kind ELSE 'candidate' END)=%s)
), words AS (
    SELECT revision_id,part,lex,ts_rank(lex,q.terms) AS weight
      FROM visible CROSS JOIN q
     WHERE %s AND lex @@ q.terms
     ORDER BY weight DESC, revision_id DESC,part LIMIT %s
), distances AS (
    SELECT revision_id,part,embedding <=> q.vec AS distance
      FROM visible CROSS JOIN q
     WHERE q.vec IS NOT NULL AND embedding IS NOT NULL AND model=%s
       AND vector_dims(embedding)=vector_dims(q.vec) AND (%s OR lex @@ q.terms)
     ORDER BY distance,revision_id DESC,part LIMIT %s
), k AS (
    SELECT revision_id,part,dense_rank() OVER (ORDER BY weight DESC) AS keyword_rank,
           CASE WHEN q.vec IS NULL THEN 1.0
                ELSE (SELECT count(*) FROM unnest(q.parts) t
                            WHERE t = ANY(tsvector_to_array(lex)))::float8 / cardinality(q.parts)
           END AS weight_part
      FROM words CROSS JOIN q
), v AS (
    SELECT revision_id,part,dense_rank() OVER (ORDER BY distance) AS vector_rank,
           1-distance AS cosine
      FROM distances WHERE distance <= %s
)
"""

# 只把已经通过项目、类别与有效性检查的两路候选交给融合器，不在 SQL 中提前截断修订。
_CANDIDATES = _CHANNELS + """
SELECT m.id,m.project,m.topic,m.version,m.title,c.snippet AS body,m.state,m.kind,m.evidence,
       weight_part,cosine,keyword_rank,vector_rank,c.model,c.start_at AS "offset",c.end_at AS end_offset,
       char_length(m.body) AS total_chars
  FROM (k FULL JOIN v USING (revision_id,part)) AS f
  JOIN memory_revision m ON m.id=f.revision_id
  JOIN search_chunk c ON c.revision_id=f.revision_id AND c.part=f.part
 ORDER BY keyword_rank NULLS LAST,m.id DESC,f.part
"""

# 单路检索或框架故障均保留原 PostgreSQL 排序。输入与框架路径共享全部过滤条件。
_SEARCH = _CHANNELS + """
, fused AS (
    SELECT revision_id,part,keyword_rank,vector_rank,cosine,
           COALESCE(weight_part/(10 + keyword_rank),0) +
           COALESCE(1::float8/(10 + vector_rank),0) AS score
      FROM k FULL JOIN v USING (revision_id,part)
), best AS (
    SELECT DISTINCT ON (revision_id) * FROM fused
     ORDER BY revision_id, score DESC, keyword_rank NULLS LAST, part
)
SELECT m.id,m.project,m.topic,m.version,m.title,c.snippet AS body,m.state,m.kind,m.evidence,
       f.score,f.cosine,f.keyword_rank,f.vector_rank,c.model,c.start_at AS "offset",c.end_at AS end_offset,
       char_length(m.body) AS total_chars
  FROM best f JOIN memory_revision m ON m.id=f.revision_id
  JOIN search_chunk c ON c.revision_id=f.revision_id AND c.part=f.part
 ORDER BY f.score DESC,f.keyword_rank NULLS LAST,m.id DESC LIMIT %s
"""


def _fusion():
    """可在本机启动时明确切回原检索，缺失框架时单路功能仍可用。"""
    if os.getenv("KB_FUSION") == "postgresql":
        return None
    from . import llama_fusion
    return llama_fusion


def fusion_status():
    """在接收请求前预热框架，健康检查中区分主动停用与加载失败。"""
    try:
        engine = _fusion()
        if engine is None:
            return {"fusion": "postgresql", "fusion_fallback": None}
        engine.fuse([dict(id=1, offset=0, keyword_rank=1, vector_rank=1, weight_part=1.0)], 1)
        return {"fusion": "llamaindex", "llamaindex_version": engine.__version__, "fusion_fallback": None}
    except Exception:
        return {"fusion": "postgresql", "fusion_fallback": "llamaindex_unavailable"}


def search(conn, project, query, limit=10, include_history=False, encode=None, mode='hybrid',
           category='all', *, trace=None, recallable_only=False):
    """严格限制项目与历史范围。关键词模式仅用全文，向量模式不借用关键词名次。"""
    if not isinstance(project, str) or not project.strip():
        raise ValueError('需要指定项目')
    if not isinstance(query, str) or len(query) > 2048:
        raise ValueError('查询应为不超过 2048 字符的文本')
    if category not in CATEGORIES:
        raise ValueError('检索类别无效')
    if mode not in ('keyword', 'vector', 'hybrid'):
        raise ValueError('不支持的检索模式')
    if type(limit) is not int or not 1 <= limit <= 100 or type(include_history) is not bool:
        raise ValueError('无效的检索范围')
    # tokens 只产生中英文与数字。排除 tsquery 运算符，所有内容都用 SQL 参数传递。
    terms = list(dict.fromkeys(tokens(query)))[:128]
    if not terms:
        return []
    # 主动提示先排除待审项再排名。人工确认与智能归档保留各自的来源和状态。
    states = ['confirmed', 'archived'] if recallable_only else ['candidate', 'confirmed', 'archived']
    if include_history and not recallable_only:
        states.extend(['superseded', 'rejected', 'retired'])
    model, vec = (None, None) if mode == 'keyword' else _embedding(query, encode)
    size = max(64, limit * 4)
    # pgvector 返回余弦距离，神经模型保留相似度至少 0.40 的候选，词项哈希另有交集约束。
    max_distance = 0.9 if model == HASH_MODEL else 0.60
    params = (
        ' | '.join(terms), vec, terms, project, project, states, include_history,
        category, category, mode != 'vector', size,
        model, encode is not None, size, max_distance,
    )
    if mode == "hybrid":
        if trace is None:
            trace = {}
        trace["fusion"] = "postgresql"
        try:
            engine = _fusion()
        except Exception:
            engine = None
            trace["fusion_fallback"] = "llamaindex_unavailable"
        if engine is not None:
            # 数据库异常照常抛出。只在框架本身失效时使用同一只读快照重新排序。
            candidates = conn.execute(_CANDIDATES, params).fetchall()
            try:
                rows = engine.fuse(candidates, limit)
            except Exception:
                trace["fusion_fallback"] = "llamaindex_failed"
            else:
                trace.update(fusion="llamaindex", llamaindex_version=engine.__version__)
                return rows
    return conn.execute(_SEARCH, (*params, limit)).fetchall()
