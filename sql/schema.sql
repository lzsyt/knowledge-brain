-- VFull 4.1 独立库，单个实例内保存决策、修订、审阅和可重建索引。
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS kb_project (
    project text PRIMARY KEY
);
-- 每个工程可登记多个根，根归属按最深匹配规则解析。
CREATE TABLE IF NOT EXISTS project_root (
    root text PRIMARY KEY,
    project text NOT NULL REFERENCES kb_project
);
CREATE TABLE IF NOT EXISTS memory_revision (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project text NOT NULL REFERENCES kb_project,
    topic text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    title text NOT NULL,
    body text NOT NULL,
    kind text NOT NULL,
    state text NOT NULL DEFAULT 'candidate'
        CHECK (state IN ('candidate','confirmed','superseded','rejected','retired')),
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- 以项目锁串行分配版本。此索引用于同主题历史、替代关系和冲突判断。
CREATE INDEX IF NOT EXISTS memory_topic ON memory_revision(project,topic,version DESC);
CREATE TABLE IF NOT EXISTS review_event (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id bigint NOT NULL REFERENCES memory_revision,
    decision text NOT NULL CHECK (decision IN ('confirm','reject','supersede','retire','source_update')),
    reason text NOT NULL,
    related_id bigint REFERENCES memory_revision,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS review_by_revision ON review_event(revision_id,event_id);
CREATE TABLE IF NOT EXISTS search_chunk (
    revision_id bigint NOT NULL REFERENCES memory_revision,
    part integer NOT NULL DEFAULT 0,
    start_at integer NOT NULL DEFAULT 0,
    end_at integer NOT NULL DEFAULT 0,
    snippet text NOT NULL DEFAULT '',
    project text NOT NULL REFERENCES kb_project,
    lex tsvector NOT NULL,
    embedding vector,
    model text NOT NULL,
    PRIMARY KEY (revision_id,part)
);
CREATE INDEX IF NOT EXISTS lex_gin ON search_chunk USING gin(lex);
CREATE INDEX IF NOT EXISTS search_scope ON search_chunk(project);
-- 主动复核的观测记录与人工决定分离，绝不从文件变化自动推导新结论。
CREATE TABLE IF NOT EXISTS proof_check (
    revision_id bigint PRIMARY KEY REFERENCES memory_revision,
    result text NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
