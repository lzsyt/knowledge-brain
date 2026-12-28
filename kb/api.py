"""可信写入入口与只读检索共用的工程记忆 API。项目绑定由本地操作员指定。"""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re

from psycopg.types.json import Jsonb

from . import database, evidence, hook, retrieval, model as inference
from .model import encoder

INACTIVE = {"rejected", "superseded", "retired"}
REVIEW_BLOCKERS = {"changed", "missing", "unavailable", "conflict", "invalid_review",
                   "scope_changed", "needs_review", "comparison_limited", "invalid_declaration"}
PROJECT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")


def _source_issue(source):
    """统一读取、待审和确认的限制。归档定位失效不能降级成普通手工记录。"""
    if source.get("state") in INACTIVE:
        return source["state"]
    if source.get("source_changed_since_review"):
        return "changed"
    if source.get("status") in REVIEW_BLOCKERS:
        return source["status"]
    if source.get("source_mode") == "GIT_SOURCE" and source.get("type") != "file":
        return "unavailable"
    # 迁移记录交换的只是索引摘要和原始引用，接收端不能据此确认原文。
    if source.get("type") == "import" and source["proof"]["type"] == "codex":
        return "unavailable"
    return None


def _text(value, size):
    """限制非结构化输入，避免凭据、空消息或异常长片段进入数据库。"""
    if (not isinstance(value, str) or not value.strip() or len(value) > size
            or evidence.sensitive(value)):
        raise ValueError("文本缺失、超长或涉及敏感信息")
    return value.strip()


def _id(value):
    """JSON true 不能当成修订 1。"""
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("修订编号无效")
    return value


def discussion_topic(body):
    """实时采集与历史导入按相同的规范化原句识别重复讨论。"""
    return "discussion-" + sha256(" ".join(body.casefold().split()).encode()).hexdigest()


class Brain:
    """一个实例固定服务一个项目。首次登记写入根目录，以后不能通过请求切换。"""

    def __init__(self, project, root, *, readonly=False, register=True):
        if not isinstance(project, str) or not PROJECT.fullmatch(project):
            raise ValueError("项目标识无效")
        self.project = project
        self.readonly = readonly
        self.root = Path(root).absolute()
        if not self.root.is_dir() or self.root == self.root.parent or self.root.resolve(strict=True) != self.root:
            raise ValueError("需要独立的项目目录")
        with self.db(write=register and not readonly, register=register and not readonly):
            pass

    @contextmanager
    def db(self, *, write=False, register=False):
        """写入按项目加锁，读操作使用同一只读快照，避免命中后复核看到不同版本。"""
        if self.readonly and write:
            raise ValueError("只读会话")
        with database.connect() as conn:
            if not write:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL search_path = pg_catalog, public")
            target = (self.project, str(self.root))
            if not conn.execute("SELECT 1 FROM project_root WHERE project=%s AND root=%s", target).fetchone():
                if not register:
                    raise ValueError("项目与根目录未绑定")
                database.register(conn, {self.project: [str(self.root)]})
            if write:
                conn.execute("SELECT 1 FROM kb_project WHERE project=%s FOR UPDATE", (self.project,))
            yield conn

    def _check(self, conn, source):
        """始终按证据采集时的项目根复核，禁止同名文件跨根替代。"""
        paths = database.roots(conn)
        origin = source.get("root")
        if origin not in paths.get(self.project, ()):
            return {"status":"unavailable", "reason":"证据目录不再归属当前项目"}
        return evidence.verify(Path(origin), source, roots=paths)

    def _one(self, conn, rid):
        """修订 ID 只在已绑定的项目中有效。"""
        row = conn.execute("SELECT * FROM memory_revision WHERE project=%s AND id=%s",
                           (self.project, _id(rid))).fetchone()
        if not row:
            raise ValueError("无可访问的修订")
        return row

    def _add(self, conn, topic, title, body, kind, source, encode, *, archived=False):
        """原文与索引一起提交。只有本机后台通过智能筛选的对话能直接进入自动归档状态。"""
        if archived and (source.get("origin") != "automatic" or not source.get("smart")):
            raise ValueError("缺少智能归档依据")
        row = conn.execute("""
            INSERT INTO memory_revision(project,topic,version,title,body,kind,evidence,state)
            SELECT %s,%s,coalesce(max(version),0)+1,%s,%s,%s,%s,%s
            FROM memory_revision WHERE project=%s AND topic=%s RETURNING *
        """, (self.project, topic, title, body, kind, Jsonb(source),
              "archived" if archived else "candidate", self.project, topic)).fetchone()
        retrieval.index_revision(conn, row, encode)
        return self._detail(conn, row)

    def remember(self, topic, title, body, kind="decision", path=None, start=None, end=None):
        """记录一条明确提供的知识，可绑定项目文件的行范围。"""
        topic, title = _text(topic, 160), _text(title, 240)
        _text(body, 1024 * 1024)
        kind = _text(kind, 48)
        if path is None and (start is not None or end is not None):
            raise ValueError("指定行号时必须提供路径")
        source = {"type": "manual"}
        encode = encoder()
        with self.db(write=True) as conn:
            if path is not None:
                proof = evidence.capture(self.root, path, start, end, roots=database.roots(conn))
                source = dict(type="file", root=str(self.root), **proof)
            return self._add(conn, topic, title, body, kind, source, encode)

    def import_record(self, topic, title, body, kind, source):
        """外部交换记录按确切来源去重，不继承历史授权，不允许同号覆盖。"""
        topic, title, kind = _text(topic, 160), _text(title, 240), _text(kind, 48)
        _text(body, 1024 * 1024)
        ref = _text(source["ref"], 300)
        digest = sha256(body.encode()).hexdigest()
        if (source.get("type") != "import" or source.get("sha256") != digest
                or source.get("project") != self.project
                or source.get("state") not in INACTIVE | {"candidate", "confirmed"}):
            raise ValueError("交换记录校验失败")
        with self.db(write=True) as conn:
            # 同一实例回灌自己的原生记录时，原始修订本身已是该来源，避免制造重复候选。
            original = conn.execute("""
                SELECT topic,title,kind,body FROM memory_revision WHERE project=%s AND id=%s
                    AND version=%s AND created_at=%s::timestamptz
            """, (self.project,source["id"],source["version"],source["created_at"])).fetchone()
            if original:
                if (original["topic"],original["title"],original["kind"],original["body"]) != (
                        topic,title,kind,body):
                    raise ValueError("导入内容与原始修订冲突")
                return None
            existing = conn.execute("""
                SELECT id,topic,title,kind,body,evidence FROM memory_revision
                WHERE project=%s AND evidence->>'type'='import' AND evidence->>'ref'=%s
            """, (self.project,ref)).fetchone()
            if existing:
                prior = existing["evidence"]
                # 只有同一来源、原文、定位和修订完全一致，才可同步撤回。正向状态不会替代本地审阅。
                if (existing["topic"], existing["title"], existing["kind"], existing["body"]) != (
                        topic, title, kind, body) or dict(prior, state=source["state"]) != source:
                    raise ValueError("同一来源对应的内容或定位冲突")
                if prior == source or source["state"] not in INACTIVE or prior["state"] in INACTIVE:
                    return None
                conn.execute("UPDATE memory_revision SET evidence=%s WHERE project=%s AND id=%s",
                             (Jsonb(source), self.project, existing["id"]))
                conn.execute("""
                    INSERT INTO review_event(revision_id,decision,reason)
                    VALUES (%s,'source_update',%s)
                """, (existing["id"], "导入来源状态变化 " + prior["state"] + " → " + source["state"]))
                return {"source_updated": True}
            return self._add(conn, topic, title, body, kind, source, encoder())

    def capture(self, text, topic=None, *, cwd=None):
        """显式提交讨论，存候选原句、行号和来源摘要，不保存整段聊天。"""
        if cwd is not None and (hook.capture_declined(text) or hook.declined(text)):
            return []
        items = evidence.extract(text)
        if not items:
            return []
        encode = encoder()
        digest = sha256(text.encode()).hexdigest()
        rows = []
        with self.db(write=True) as conn:
            if cwd is not None:
                # 旧版 full learn 也属于自动采集。项目写锁内核对开关，暂停后不得再写候选。
                if not conn.execute("SELECT archive_enabled FROM kb_project WHERE project=%s",
                                    (self.project,)).fetchone()["archive_enabled"]:
                    return []
                conn.execute("LOCK TABLE project_root IN SHARE MODE")
                if hook.automatic_binding(database.roots(conn), cwd) != (self.project, str(self.root)):
                    raise ValueError("采集目录已不属于当前项目")
            for item in items:
                body = _text(item["body"], 1024)
                key = discussion_topic(body) if topic is None else _text(topic, 160)
                if conn.execute("SELECT 1 FROM memory_revision WHERE project=%s AND topic=%s AND body=%s",
                                (self.project, key, body)).fetchone():
                    continue
                source = dict(type="discussion", line=item["line"], sha256=digest)
                rows.append(self._add(conn, key, item["title"], body, item["kind"], source, encode))
        return rows

    def review(self, id, action, reason, replaces=None, *, expected_state=None):
        """人工确认、拒绝或显式替代。只更新状态，原文不动，两端都有审阅记录。"""
        reason = _text(reason, 1024)
        if action not in ("confirm", "reject", "retire") or (replaces is not None and action != "confirm"):
            raise ValueError("不支持的复核操作")
        with self.db(write=True) as conn:
            row = self._one(conn, id)
            if expected_state is not None and row["state"] != expected_state:
                raise ValueError("记录状态已改变，请刷新")
            if row["state"] != "candidate" and not (action in ("reject", "retire")
                                                    and row["state"] in ("confirmed", "archived")):
                raise ValueError("修订已审阅")
            if action == "confirm" and _source_issue(row["evidence"]):
                raise ValueError("来源失效、变化或无法核验，需重新核实后再确认")
            if action == "confirm" and row["evidence"]["type"] == "file":
                if self._check(conn, row["evidence"])["status"] != "match":
                    raise ValueError("证据已变化，请重新采集")

            def change(target, state, decision, related):
                """同一事务内保存本地状态和审核记录。"""
                conn.execute("UPDATE memory_revision SET state=%s WHERE project=%s AND id=%s",
                             (state, self.project, target))
                conn.execute("""
                    INSERT INTO review_event(revision_id,decision,reason,related_id)
                    VALUES (%s,%s,%s,%s)
                """, (target, decision, reason, related))

            if replaces is not None:
                old = self._one(conn, replaces)
                if (old["state"] not in ("confirmed", "archived") or row["topic"] != old["topic"]
                        or old["version"] >= row["version"]):
                    raise ValueError("只能替代同主题的早期确认修订")
                change(replaces, "superseded", "supersede", id)
            elif action == "confirm" and (
                    row["evidence"].get("dispute") or
                    (row["evidence"].get("origin") == "automatic" and row["kind"] == "correction")):
                # 逐条审核期间的更正没有智能冲突标记。用户确认后才替代同主题的唯一旧机器结论，
                # 待审期间仍可召回旧版。人工记录和新于本候选的结论始终不能在这里被替代。
                prior = conn.execute("""
                    SELECT id FROM memory_revision WHERE project=%s AND topic=%s
                        AND state='archived' AND version<%s
                """, (self.project, row["topic"], row["version"])).fetchall()
                if len(prior) == 1:
                    replaces = prior[0]["id"]
                    change(replaces, "superseded", "supersede", id)
            states = {"confirm": "confirmed", "reject": "rejected", "retire": "retired"}
            change(id, states[action], action, replaces)
            return self._detail(conn, self._one(conn, id))

    def _detail(self, conn, row, *, full=True):
        """声明状态、文件验证和竞争结论分别报告。冲突检测不依赖当前召回列表。"""
        record = dict(row)
        rid = row["id"]
        record["ref"] = f"{self.project}:{rid}"
        if "created_at" in record:
            record["created_at"] = record["created_at"].isoformat()
        if full:
            record["reviews"] = conn.execute("""
                SELECT decision,reason,related_id,created_at::text AS reviewed_at
                FROM review_event WHERE revision_id=%s ORDER BY event_id
            """, (rid,)).fetchall()
        # 保留本地 state。使用状态优先反映已经失效的来源，不能因一次导入变回普通候选。
        source_issue = _source_issue(row["evidence"])
        status = row["state"]
        if status not in INACTIVE and source_issue:
            status = source_issue
        record["category"] = retrieval.category(row["kind"])
        record["conflicts"] = []
        if status in ("confirmed", "archived"):
            others = conn.execute("""
                SELECT id FROM memory_revision WHERE project=%s AND topic=%s AND id<>%s
                   AND (state IN ('confirmed','archived') OR
                        (state='candidate' AND evidence->>'dispute'='true'))
                   AND coalesce(evidence->>'state','') NOT IN ('rejected','superseded','retired')
                   ORDER BY id DESC LIMIT 20
            """, (self.project, row["topic"], rid)).fetchall()
            if others:
                record["conflicts"] = [r["id"] for r in others]
                status = "conflict"
        if row["evidence"]["type"] == "file":
            check = self._check(conn, row["evidence"])
            if status not in INACTIVE and check["status"] != "match":
                status = check["status"]
        elif source_issue == "unavailable":
            check = {"status": "unavailable", "reason": "缺少本项目可核验的来源"}
        else:
            check = {"status": "not_applicable", "reason": "没有关联可自动核验的文件"}
        record.update(status=status, verification=check)
        # 原句摘录只在本地审核页展示，不经搜索、历史或 MCP 提供给客户端。
        record["evidence"] = {k:v for k,v in row["evidence"].items() if k not in ("root", "quote")}
        if "root" in row["evidence"]:
            record["evidence"]["root_id"] = sha256(row["evidence"]["root"].encode()).hexdigest()[:16]
        return record

    def read(self, id, offset=0, limit=4096):
        """按确切修订读取，保留历史结论、复核依据和替代指针。"""
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 16384:
            raise ValueError("分页范围无效")
        with self.db() as conn:
            row = self._detail(conn, self._one(conn, id))
        total = len(row["body"])
        if offset >= total:
            raise ValueError("越过正文末尾")
        end = min(total,offset+limit)
        row.update(body=row["body"][offset:end], offset=offset, total_chars=total,
                   next_offset=end if end < total else None, complete=offset==0 and end==total)
        return row

    def history(self, topic, limit=20):
        """按主题追踪历次决策，不假定编号最大的就是有效结论。"""
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("条数越界")
        with self.db() as conn:
            rows = conn.execute("""
                SELECT * FROM memory_revision WHERE project=%s AND topic=%s
                ORDER BY version DESC LIMIT %s
            """, (self.project, _text(topic, 160), limit)).fetchall()
            result = []
            for row in rows:
                length = len(row["body"])
                row.update(body=row["body"][:512], total_chars=length, complete=length<=512)
                result.append(self._detail(conn, row))
            return result

    def search(self, query, limit=5, include_history=False, mode="auto", category="all", *, recallable_only=False):
        """仅查询指定项目，语义模型不可用时明确提示关键词降级。"""
        query = _text(query, 2048)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("查询条数越界")
        if type(include_history) is not bool:
            raise ValueError("历史范围必须是布尔值")
        if category not in retrieval.CATEGORIES or mode not in ("auto", "rerank", "keyword", "vector", "hybrid"):
            raise ValueError("检索模式或类别无效")
        refine = mode in ("rerank", "auto")
        reason = "explicit" if mode != "auto" else "not_available"
        actual, degraded, encode = ("hybrid" if refine else mode), None, None
        if actual in ("hybrid", "vector"):
            try:
                encode = encoder()
            except Exception:  # 仅捕获模型初始化，不掩盖数据库故障。
                if actual != "hybrid":
                    raise ValueError("向量模型不可用") from None
                actual, degraded = "keyword", "model_unavailable"
        model = encode.model if encode else retrieval.HASH_MODEL
        with self.db() as conn:
            if actual != "keyword" and conn.execute("""
               SELECT 1 FROM search_chunk c JOIN memory_revision m ON c.revision_id=m.id
               WHERE c.project=%s AND m.project=c.project AND c.model<>%s
                 AND (%s::text='all' OR CASE WHEN m.kind IN ('workflow','document')
                         THEN m.kind ELSE 'candidate' END=%s)
                 AND (%s OR (m.state IN ('candidate','confirmed','archived')
                      AND coalesce(m.evidence->>'state','') NOT IN ('superseded','rejected','retired')))
               LIMIT 1
            """, (self.project, model, category, category, include_history)).fetchone():
                if actual == "vector":
                    raise ValueError("索引模型不同，需要重建索引")
                actual, degraded = "keyword", "reindex_required"
            trace = dict(fusion='none', fusion_fallback=None)
            try:
                # 追溯历史时多取几条，避免同一主题的反复修订占满候选。
                retrospective = include_history and category in ("workflow", "candidate") and mode == "auto"
                count = 20 if retrospective else (max(8, limit) if refine else limit)
                rows = retrieval.search(conn, self.project, query, count, include_history, encode, actual,
                                        category, trace=trace, recallable_only=recallable_only)
            except retrieval.EncodingError:
                if actual != "hybrid":
                    raise
                actual, degraded = "keyword", "inference_failed"
                rows = retrieval.search(conn, self.project, query, count, include_history, None, actual, category,
                                        recallable_only=recallable_only)
            if mode == "auto" and actual == "hybrid":
                reason = retrieval.rerank_reason(query, rows)
                refine = reason == "competitive"
            if refine and actual == "hybrid" and rows:
                # 精排只使用本项目候选正文。失败保留原排序，并明确标出原因。
                try:
                    if mode == "auto":
                        terms = set(retrieval.tokens(query))
                        texts = [retrieval.excerpt(terms, r) for r in rows]
                    else:
                        texts = [r["title"]+" "+r["body"] for r in rows]
                    logits = inference.rerank(query, texts)
                    if logits is not None:
                        for item, score in zip(rows, logits, strict=True):
                            item["rerank_score"] = score
                        # 两种排序按倒数名次融合，保留精确的工程标识符和语义改写两端的命中。
                        cross = sorted(rows, key=lambda r: r["rerank_score"], reverse=True)
                        ranks = {r["id"]: i for i, r in enumerate(cross, 1)}
                        for i, row in enumerate(rows, 1):
                            row["hybrid_score"] = row["score"]
                            weight = 0.55 if mode == "auto" else 0.48
                            row["score"] = (1 - weight) / (2 + i) + weight / (2 + ranks[row["id"]])
                        rows.sort(key=lambda r: r["score"], reverse=True)
                        actual = "rerank"
                    else:
                        degraded = "reranker_off"
                except Exception:
                    degraded = "reranker_unavailable"
            if retrospective:
                # 每个主题先展示最相关的一条，再用同主题的其他版本补足剩余名额。
                seen, primary, rest = set(), [], []
                for item in rows:
                    (rest if item["topic"] in seen else primary).append(item)
                    seen.add(item["topic"])
                rows = primary + rest
            rows = rows[:limit]
            return {**trace, "mode": actual, "category": category, "rank_reason": reason,
                    "encoder": model if actual != "keyword" else None,
                    "degraded": degraded, "hits": [self._detail(conn, r, full=False) for r in rows]}

    def recall(self, prompt, *, rerank=True, recallable_only=False):
        """高并发时可省去精排。两种路径都按相同的范围、历史状态与证据门槛过滤。"""
        # 历史问法可以看到带明确警示的过期来源。当前决策查询不主动召回已退役记录。
        historical = bool(re.search(
            r"之前|历史|当时|原来|曾经|上次|过去|以前|最初|原先|后来|那次|旧版|早期|"
            r"\b(?:previous(?:ly)?|original(?:ly)?|history|historical|earlier|used to|did we)\b",
            prompt, re.I))
        mode = "auto" if rerank else "hybrid"
        hits = self.search(prompt, limit=5, mode=mode, include_history=historical and not recallable_only,
                           recallable_only=recallable_only)["hits"]
        terms = set(retrieval.tokens(prompt))
        answers = []
        for row in hits:
            # 只允许有效的智能归档或人工确认结果进入自动提示。过期、冲突和撤销均拦截。
            if row["evidence"].get("origin") == "automatic" and row["status"] not in ("confirmed", "archived"):
                continue
            if (row["status"] in ("missing", "unavailable", "rejected")
                    or row["evidence"].get("state") == "rejected"):
                continue
            matches = terms.intersection(retrieval.tokens(row["title"]+" "+row["body"]))
            # 明确的多词命中可弥补跨编码器对短标题和短答案的低分。无语义时只投放强词法命中。
            exact = len(matches) >= 2 and len(matches) >= len(terms) * 0.40
            identifier = any(t.isascii() and len(t) >= 8 for t in matches)
            useful = exact or identifier or row.get("rerank_score", -100) > -2.0
            cosine = row.get("cosine") or 0
            useful = useful or cosine >= 0.61 or (cosine >= 0.51 and len(matches) >= 2)
            if useful and terms:
                answers.append({k: row[k] for k in ("id", "version", "status", "project")})
        return answers[:3]

    def reindex(self):
        """只重建当前项目派生数据，不改知识原文和复核历史。"""
        encode = encoder()
        with self.db(write=True) as conn:
            count = 0
            with conn.cursor(name="rebuild") as cursor:
                cursor.execute("SELECT id,project,title,body FROM memory_revision WHERE project=%s",
                               (self.project,))
                for row in cursor:
                    retrieval.index_revision(conn, row, encode)
                    count += 1
            return {"count": count, "model": encode.model if encode else retrieval.HASH_MODEL}

    def pending(self, after=0, *, archived=False):
        """按单调编号分别列出当前项目的待审条目和可撤销的自动归档条目。"""
        if type(after) is not int or not 0 <= after < 2**63:
            raise ValueError("分页起点无效")
        with self.db() as conn:
            rows = conn.execute("""
                SELECT id,topic,title,kind,version,evidence
                FROM memory_revision WHERE project=%s AND state=%s AND id>%s
                ORDER BY id LIMIT 51
            """, (self.project,"archived" if archived else "candidate",after)).fetchall()
        for row in rows:
            source = row.pop("evidence")
            row.update(source=source["type"], status=_source_issue(source) or ("archived" if archived else "candidate"))
        return {"project":self.project, "items":rows[:50],
                "next_after":rows[49]["id"] if len(rows)>50 else None}

    def audit(self):
        """主动复查所有在用的文件依据和冲突，报告线索，不因代码变动自动改写业务结论。"""
        issues, total = [], 0
        with self.db() as conn:
            with conn.cursor(name="audit") as cursor:
                cursor.execute("""
                    SELECT * FROM memory_revision WHERE project=%s
                        AND state IN ('candidate','confirmed','archived') ORDER BY id
                """, (self.project,))
                for item in cursor:
                    total += 1
                    row = self._detail(conn, item, full=False)
                    if row["status"] not in ("confirmed", "candidate", "archived"):
                        issues.append({"id": row["id"], "topic": row["topic"], "status": row["status"],
                                       "conflicts": row["conflicts"], "check": row["verification"]["status"]})
        return {"project": self.project, "examined": total, "issues": issues}
