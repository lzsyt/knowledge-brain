-- VFull 4.2 独立库，单个实例内保存决策、修订、审阅和可重建索引。
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS kb_project (
    project text PRIMARY KEY
);
-- 开关只影响显式接入的客户端。原有 4.1 数据库在升级时补列，登记项目不会触发采集。
ALTER TABLE kb_project ADD COLUMN IF NOT EXISTS archive_enabled boolean NOT NULL DEFAULT true;
-- 接入权限与审核方式独立。升级保留原有暂停状态，只有新增的配对发言可走智能归档。
ALTER TABLE kb_project ADD COLUMN IF NOT EXISTS archive_mode text NOT NULL DEFAULT 'smart'
    CHECK (archive_mode IN ('smart','manual'));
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
        CHECK (state IN ('candidate','archived','confirmed','superseded','rejected','retired')),
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- 自动归档不冒充人工确认。旧安装只在首次升级时扩展状态约束，不批量改动修订。
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_constraint WHERE conrelid='memory_revision'::regclass
               AND conname='memory_revision_state_check' AND pg_get_constraintdef(oid) NOT LIKE '%archived%') THEN
        ALTER TABLE memory_revision DROP CONSTRAINT memory_revision_state_check,
            ADD CONSTRAINT memory_revision_state_check
            CHECK (state IN ('candidate','archived','confirmed','superseded','rejected','retired'));
    END IF;
END $$;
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
-- 客户端入口按用户安装。只有主动启用的客户端、平台和登记根组合可接收消息。
-- 配置变更通过表锁串行处理，重复启用由应用检查。旧安装默认不启用任何目录。
CREATE TABLE IF NOT EXISTS auto_binding (
    root text NOT NULL REFERENCES project_root,
    client text NOT NULL,
    target text NOT NULL
);
-- 仅在本机暂存尚未提炼的轮次。会话和回合只记摘要，提炼、索引和移除队列同事务。
CREATE TABLE IF NOT EXISTS auto_turn (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project text NOT NULL REFERENCES kb_project,
    root text NOT NULL REFERENCES project_root,
    cwd text NOT NULL,
    client text NOT NULL,
    target text NOT NULL,
    session_hash text NOT NULL,
    turn_hash text NOT NULL,
    prompt text NOT NULL,
    answer text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS auto_turn_session ON auto_turn(session_hash, id);
-- 旧队列及逐条审核期间的发言始终待审，切回智能模式不会放宽历史采集条件。
ALTER TABLE auto_turn ADD COLUMN IF NOT EXISTS smart boolean NOT NULL DEFAULT false;

-- 本地用户逐个登记根启用。只记录启用时间及已处理的零点边界，未启用时不扫描会话。
CREATE TABLE IF NOT EXISTS chat_source (
    root text NOT NULL REFERENCES project_root,
    sessions_dir text NOT NULL,
    since_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    through_at timestamptz
);
-- 聊天独立于正式知识。仅保存词项、不可直接还原的文件标识和校验信息，不存问答正文。
CREATE TABLE IF NOT EXISTS chat_message (
    root text NOT NULL REFERENCES project_root,
    file_key text NOT NULL,
    session_hash text NOT NULL,
    turn_pos bigint NOT NULL,
    role text NOT NULL,
    spoken_at timestamptz NOT NULL,
    digest text NOT NULL,
    lex tsvector NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_lookup ON chat_message(root,digest);
CREATE INDEX IF NOT EXISTS chat_terms ON chat_message USING gin(lex);
COMMIT;
