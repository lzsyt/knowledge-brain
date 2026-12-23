"""仅在隔离实验库跑单连接规模回归。合成向量用于验证距离排序，不评估语义。"""

import json
import math
import statistics
import time

import psycopg
from psycopg.rows import dict_row

from kb.retrieval import search
from tests.recovery import guard, verify_connection, SOURCE

CATEGORIES = ['缓存', '索引', '修订', '分支', '告警', '超时', '路由', '构建']
MODES = ('keyword', 'vector', 'hybrid')


def synthetic_vector(question):
    """两个不同频率的 384 维波形组合成可精确复算的 768 维向量。"""
    name, code = question.removeprefix('为什么').split()
    key = int(code.removeprefix('module')) * 8 + CATEGORIES.index(name)
    return [math.sin((freq + 1) * j) for freq in (key % 384, key // 384) for j in range(1, 385)]


synthetic_vector.dim = 768
synthetic_vector.model = 'synthetic-sine-768'


def prepare(db):
    """只复制实验表的结构与索引，无外键、触发器及默认序列，写入前先检查实际解析的表。"""
    if not db.execute("""
        SELECT current_database() = 'kb_full_qa' AND inet_server_addr() IS NULL AS local_lab
    """).fetchone()['local_lab']:
        raise RuntimeError('仅允许实验库 Unix 套接字')
    db.execute('SET LOCAL search_path = pg_temp, pg_catalog, public')
    db.execute("""
        CREATE TEMP TABLE memory_revision (
            LIKE public.memory_revision INCLUDING CONSTRAINTS INCLUDING INDEXES
        ) ON COMMIT DROP
    """)
    db.execute("""
        CREATE TEMP TABLE search_chunk (
            LIKE public.search_chunk INCLUDING CONSTRAINTS INCLUDING INDEXES
        ) ON COMMIT DROP
    """)
    count = db.execute("""
        SELECT count(*) AS n FROM pg_class
         WHERE oid IN ('memory_revision'::regclass, 'search_chunk'::regclass)
           AND relnamespace = pg_my_temp_schema() AND relpersistence = 't'
    """).fetchone()['n']
    if count != 2:
        raise RuntimeError('未正确绑定临时表')

    # B 项目复制 A 每第十四条，具有更大的修订 ID。漏掉项目过滤就会排在 A 前面。
    db.execute("""
        INSERT INTO pg_temp.memory_revision
            (id, project, topic, version, title, body, kind, state, evidence, created_at)
        SELECT i, CASE WHEN i <= 14000 THEN 'scale-a' ELSE 'scale-b' END,
               'topic-' || n, 1, (%s::text[])[mod(n, 8) + 1] || ' module' || (n / 8),
               '组件 检查 zone' || mod(n, 47), 'decision', 'confirmed',
               '{"synthetic":true}'::jsonb, now()
          FROM (SELECT i, CASE WHEN i <= 14000 THEN i ELSE (i - 14000) * 14 END n
                  FROM generate_series(1,15000) x(i)) seeds
    """, (CATEGORIES,))

    # 预计算 384 个波形，分批拼接写入，确实走 PostgreSQL 的 vector(768) 和 GIN 索引。
    for start in range(1, 15001, 1500):
        db.execute("""
            WITH bank AS MATERIALIZED (
                SELECT freq, ARRAY(SELECT sin((freq + 1) * j)::real
                                     FROM generate_series(1,384) w(j)) AS wave
                  FROM generate_series(0,383) f(freq)
            ), batch AS (
                SELECT id, project, title, body, split_part(topic, '-', 2)::int AS n
                  FROM pg_temp.memory_revision WHERE id BETWEEN %s AND %s
            )
            INSERT INTO pg_temp.search_chunk
                (revision_id, project, part, snippet, start_at, end_at, lex, embedding, model)
            SELECT id, project, 0, body, 0, char_length(body),
                   setweight(to_tsvector('simple', title), 'A') || to_tsvector('simple', body),
                   (lo.wave || hi.wave)::vector, %s
              FROM batch JOIN bank lo ON lo.freq = mod(n, 384)
                         JOIN bank hi ON hi.freq = n / 384
        """, (start, start + 1499, synthetic_vector.model))
    db.execute('ANALYZE pg_temp.memory_revision')
    db.execute('ANALYZE pg_temp.search_chunk')
    rows = db.execute("""
        SELECT project, count(*) AS n FROM pg_temp.search_chunk
         WHERE vector_dims(embedding) = 768 GROUP BY project
    """).fetchall()
    counts = {r['project']: r['n'] for r in rows}
    if counts != {'scale-a': 14000, 'scale-b': 1000}:
        raise RuntimeError('样本量或向量维度不符')
    return counts


def benchmark(db, mode):
    """预热一次，20 道主项目问题均有异项目精确副本，另测反向及空项目。"""
    samples = []
    top1 = top5 = checked = 0
    for i in range(21):
        key = (i * 47 + 1) * 14
        question = f'为什么{CATEGORIES[key % 8]} module{key // 8}'
        before = time.perf_counter()
        rows = search(db, 'scale-a', question, limit=5, encode=synthetic_vector, mode=mode)
        elapsed = (time.perf_counter() - before) * 1000
        if any(r['project'] != 'scale-a' or not 1 <= r['id'] <= 14000 for r in rows):
            raise RuntimeError('跨项目结果')
        if any(row['offset'] != 0 or row['end_offset'] != len(row['body'])
               or row['total_chars'] != len(row['body']) for row in rows):
            raise RuntimeError('分块证据与正文区间不符')
        if i:
            samples.append(elapsed)
            checked += len(rows)
            ids = [r['id'] for r in rows]
            top1 += ids[:1] == [key]
            top5 += key in ids
    other = search(db, 'scale-b', question, limit=5, encode=synthetic_vector, mode=mode)
    other_ok = bool(other and other[0]['id'] == 14000 + key // 14 and all(
        row['project'] == 'scale-b' and row['id'] > 14000 for row in other))
    empty_ok = not search(db, 'scale-empty', question, limit=5, encode=synthetic_vector, mode=mode)
    return {
        'queries': len(samples), 'top1': top1, 'top5': top5, 'scoped_hits': checked,
        'reverse_ok': other_ok, 'empty_ok': empty_ok,
        'p50_ms': round(statistics.median(samples), 2),
        'p95_ms': round(sorted(samples)[math.ceil(len(samples) * 0.95) - 1], 2),
        'max_ms': round(max(samples), 2),
        'ok': top1 == len(samples) and other_ok and empty_ok,
    }


def main():
    """所有实验数据均在会话临时表中。回滚事务后检查清理，再输出 JSON。"""
    started = time.monotonic()
    guard()
    with psycopg.connect('', dbname=SOURCE, connect_timeout=5) as db:
        verify_connection(db, SOURCE)
        db.row_factory = dict_row
        counts = prepare(db)
        setup = time.monotonic() - started
        result = {mode: benchmark(db, mode) for mode in MODES}
        db.rollback()
        clean = db.execute("""
            SELECT to_regclass('pg_temp.memory_revision') IS NULL AND
                   to_regclass('pg_temp.search_chunk') IS NULL AS clean
        """).fetchone()['clean']
    passed = clean and all(r['ok'] for r in result.values())
    print(json.dumps({
        'ok': passed, 'rows': counts, 'temp_rolled_back': clean, 'dimensions': synthetic_vector.dim,
        'model': synthetic_vector.model,
        'scope': '单连接热查询，合成短文本与可复算向量。含检索调用，不含真实推理、并发或证据校验。',
        'setup_s': round(setup, 2), 'total_s': round(time.monotonic() - started, 2),
        'results': result,
    }, ensure_ascii=False))
    if not passed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
