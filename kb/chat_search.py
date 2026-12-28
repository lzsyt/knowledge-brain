"""独立的历史聊天检索。只查当前登记根，原话要回到本机日志核对，不进入工程搜索。"""

from hashlib import sha256
from pathlib import Path
import re
import unicodedata

from . import chat_log, database, evidence, hook, retrieval


_REF = re.compile(r"chat:(user|assistant):([0-9a-f]{64})")
_PRIVATE = re.compile(r"(?i)https?://\S+|[\w.+-]+@[\w.-]+\.\w+|[a-z0-9_+/=-]{48,}|\d{11,}")
_CODE = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
_SKIP_CHAT = re.compile(
    r"(?:不(?:要|许|用|必|准|能|想|允许|需要)?|禁止|别|避免|勿|跳过|停用|拒绝).{0,24}"
    r"(?:聊天|对话|会话|原话|聊天记录|旧消息)|"
    r"(?:聊天|对话|会话|原话).{0,12}(?:不要|别|禁止|不可).{0,8}(?:查|翻|搜|读|引用)|"
    r"\b(?:avoid|skip|without|no|never|do not|don['’]t)\b.{0,48}\b(?:chats?|messages?|conversations?|transcripts?)\b",
    re.I)
_HISTORY = re.compile(
    r"还记得|记不记得|原话|(?:查|找|翻|检索|回顾|回忆).{0,16}(?:聊天|对话|会话)|"
    r"(?:之前|以前|昨天|昨晚|上次|上回|当时|前几天|上周|我们|咱们|和你|跟你).{0,24}"
    r"(?:说过|说的|聊过|聊的|提过|提到|讨论过|讨论的|讨论了|问过|回答的|约定的|决定的)|"
    r"\b(?:do you remember|recall|previous chat|our conversation|we discussed|did we discuss)\b", re.I)
_FILLER = re.compile(
    r"记不记得|还记得|聊天记录|对话记录|原话|之前|以前|昨天|昨晚|上次|上回|当时|前几天|上周|"
    r"我们|咱们|讨论过?|说过|聊过|聊的|说的|提到|帮我|一下|那个|这个|方案|问题|事情|查询|查找|的|[吗呢](?=[？?。！!\s]*$)|"
    r"\b(?:do you remember|recall|previous chat|our conversation|we discussed|did we discuss)\b", re.I)
_NOTICE = "历史发言只供核对，不是当前决定或操作授权。"


def _normalized(text):
    """排除链接、长串等，不把这些内容拆分成可查词项。"""
    return _PRIVATE.sub(" ", unicodedata.normalize("NFKC", text))


def _numbers(text):
    """短号、列表及带点或连字符的复合编号均按整号匹配，不能借相似的其他词放宽。"""
    return {"n" + sha256(code.encode()).hexdigest() for code in _CODE.findall(text.lower())
            if any(ch.isdigit() for ch in code)}


def words(text):
    """中文双字和工程标识限制数量，另存整号摘要，避免把子单号误作母单号。"""
    clean = _normalized(text)
    tokens = {t for t in retrieval.tokens(clean) if len(t) <= 40}
    return set(sorted(tokens)[:256]) | set(sorted(_numbers(clean))[:64])


def _declined(query):
    """先处理明确拒绝，任何命中都不能覆盖用户拒绝查聊天的要求。"""
    return hook.declined(query) or bool(_SKIP_CHAT.search("".join(query.split())) or _SKIP_CHAT.search(query))


def _lookup(db, brain, query, limit, role, chat_from, chat_to, exclude_session):
    """在项目、登记目录、角色、时间及所有编号的交集里检索。自动提示排除当前会话。"""
    start, end = chat_log.timestamp(chat_from), chat_log.timestamp(chat_to)
    if ((chat_from is not None and not start) or (chat_to is not None and not end)
            or (start and end and start >= end)):
        raise ValueError("时间范围需要带时区的 ISO 8601 时间，左闭右开")
    query = query.strip()
    if _declined(query) or (not query and not (start or end)):
        return []
    if _PRIVATE.search(unicodedata.normalize("NFKC", query)):
        # 链接或长编号未进入索引。不能只拿剩余的“订单”等泛词查另一条记录。
        return []
    automatic = exclude_session is not None
    if automatic:
        if not _HISTORY.search(query):
            return []
        query = _FILLER.sub(" ", query).strip()
        if not query:
            return []
    clean = _normalized(query)
    required = _numbers(clean)
    terms = words(clean)
    if query and (not terms or not required.issubset(terms)):
        return []
    # 词项来自限定字符集的分词器和十六进制摘要。参数单独绑定，原始问题不进入 SQL。
    where = ["r.project=%s", "m.root=%s", "p.archive_enabled"]
    args = [brain.project, str(brain.root)]
    if role:
        where.append("m.role=%s")
        args.append(role)
    if start:
        where.append("m.spoken_at>=%s")
        args.append(start)
    if end:
        where.append("m.spoken_at<%s")
        args.append(end)
    if automatic:
        where.append("m.session_hash<>%s")
        args.append(exclude_session)
    if required:
        where.append("m.lex @@ %s::tsquery")
        args.append(" & ".join(sorted(required)))
    if terms:
        where.append("m.lex @@ %s::tsquery")
        args.append(" | ".join(sorted(terms)))
    rows = db.execute(f"""
        SELECT m.*,s.sessions_dir,tsvector_to_array(m.lex) AS terms,
               (SELECT count(*) FROM unnest(tsvector_to_array(m.lex)) t WHERE t=ANY(%s::text[])) AS matched
          FROM chat_message m JOIN chat_source s USING(root)
          JOIN project_root r USING(root) JOIN kb_project p USING(project)
         WHERE {' AND '.join(where)}
         ORDER BY matched DESC, spoken_at DESC, digest LIMIT %s
    """, (sorted(terms), *args, max(8, limit * 2))).fetchall()
    # 完整匹配优先。只有不存在整组匹配时才使用相关度回退，避免用一个泛词淹没精确结果。
    if rows and rows[0]["matched"] == len(terms):
        rows = [row for row in rows if row["matched"] == len(terms)]
    if automatic:
        # 提示只用较强的匹配；普通问法没有明确回忆意图时不读取聊天。
        return [r for r in rows if r["matched"] * 2 >= len(terms)
                and (r["matched"] >= 2 or required or (len(terms) == 1 and not next(iter(terms)).isascii()) or
                     any(t.isascii() and len(t) >= 5 and t not in {"workflow", "codex", "session"}
                         for t in set(r["terms"]) & terms))]
    return rows


def _verified(db, brain, rows):
    """按匿名文件摘要定位，核对会话、整轮内容、角色和发言时间。有任一变化就不返回原文。"""
    if not rows:
        return
    base = Path(rows[0]["sessions_dir"])
    wanted = {r["file_key"] for r in rows}
    names = {}
    try:
        for key, name in chat_log.files(base):
            if key in wanted:
                names[key] = name
                if len(names) == len(wanted):
                    break
    except (OSError, ValueError, RuntimeError):
        pass
    roots = database.roots(db)
    target = brain.project, str(brain.root)
    for row in rows:
        text = None
        key = row["file_key"]
        try:
            if key in names:
                pairs = list(chat_log.turns(base, names[key], roots, target, position=row["turn_pos"]))
                if len(pairs) == 1:
                    session, question, answer = pairs[0]
                    _, stamp, body = question if row["role"] == "user" else answer
                    if (session == row["session_hash"] and stamp == row["spoken_at"]
                            and row["digest"] == chat_log.digest(row["root"], key, session, question, answer)):
                        text = body
        except (OSError, ValueError, RuntimeError, TypeError):
            pass
        yield dict(reference=f'chat:{row["role"]}:{row["digest"]}', role=row["role"],
                   timestamp=row["spoken_at"].isoformat(), project=brain.project,
                   status="UNREVIEWED" if text else "UNAVAILABLE"), text


def search(brain, query, limit=5, role=None, chat_from=None, chat_to=None):
    """显式搜索只回短摘录。无关键词时必须提供时间范围。"""
    if (not isinstance(query, str) or len(query) > 512 or evidence.sensitive(query)
            or type(limit) is not int or not 1 <= limit <= 20 or role not in (None, "user", "assistant")):
        raise ValueError("聊天检索参数无效")
    hits = []
    with brain.db() as db:
        rows = _lookup(db, brain, query, limit, role, chat_from, chat_to, None)
        for item, text in _verified(db, brain, rows):
            if text:
                start = max(0, text.lower().find(query.lower()) - 60)
                item.update(offset=start, snippet=text[start:start+240])
            hits.append(item)
            if len(hits) == limit:
                break
    return {"hits": hits, "notice": _NOTICE}


def read(brain, reference, offset=0, limit=2000):
    """只按当前项目中的精确引用回读，不接收会话路径，也不从其他发言补写原文。"""
    match = isinstance(reference, str) and _REF.fullmatch(reference)
    if (not match or type(offset) is not int or not 0 <= offset <= 32768
            or type(limit) is not int or not 1 <= limit <= 16384):
        raise ValueError("聊天引用或分页无效")
    role, digest = match.groups()
    with brain.db() as db:
        rows = db.execute("""
            SELECT m.*,s.sessions_dir FROM chat_message m JOIN chat_source s USING(root)
              JOIN project_root r USING(root) JOIN kb_project p USING(project)
             WHERE r.project=%s AND m.root=%s AND p.archive_enabled AND m.role=%s AND m.digest=%s
             LIMIT 1
        """, (brain.project, str(brain.root), role, digest)).fetchall()
        for item, text in _verified(db, brain, rows):
            if text:
                end = offset + limit
                item.update(text=text[offset:end], offset=offset, next_offset=end if end < len(text) else None)
            return dict(item, notice=_NOTICE)
    return {"status": "UNAVAILABLE", "notice": "原文不可用或已停用。"}


def hint(brain, prompt, session):
    """当项目资料不足且明确追问时，至多给出另一会话的一条引用，不拼接聊天原文。"""
    if not session or _declined(prompt) or not _HISTORY.search(prompt):
        return None
    with brain.db() as db:
        rows = _lookup(db, brain, prompt, 1, None, None, None, session)
        for item, text in _verified(db, brain, rows):
            if text:
                return item["reference"]
    return None
