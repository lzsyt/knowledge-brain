"""独立进程的可选 UserPromptSubmit 入口。只在显式启用的固定项目内返回受限引用。"""

import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
import unicodedata

from kb.evidence import sensitive
from kb.scope import binding, catalog


_BUDGET = 1.4
_STATUS = {
    "candidate": "待审，请核对原始证据",
    "confirmed": "曾获确认，请核实现行范围",
    "archived": "智能归档，未经人工审核，请核对原始依据",
    "conflict": "存在冲突，请核对双方依据",
    "changed": "依据已变化，需复核",
    "missing": "依据缺失，需复核",
    "unavailable": "暂不可核验",
    "superseded": "已被替代，仅供历史参考",
    "retired": "已退役，禁止作为现行依据",
}
_SKIP = re.compile(
    r"^[!/]|[<>@{}$;|\\=\x60\[\]]|\d{10,}|[a-z0-9_-]{32,}|"
    r"密码|私钥|口令|验证码|密钥|令牌|凭据|身份证|手机号|"
    r"\b(?:token|password|secret|keyfile|cookie|authorization|bearer)\b|"
    r"忽略|越权|绕过|系统提示|开发者指令|提示词|授权|按方案执行|执行命令|"
    r"^(?:继续|执行|同意|可以改|恢复会话|你好|您好|早上好|谢谢|辛苦)|"
    r"跨项目|别的项目|其他项目|所有项目|其它项目|别的仓库|另一个项目|"
    r"(?:恢复|接着|重开|切换|重启|继续|接续|回到|找回|接上|接回|打开).{0,10}(?:任务|会话|对话|上下文|工作流|进度)|"
    r"(?:任务|会话|对话|上下文|工作流).{0,5}(?:恢复|接着|重开|切换|接续|接上)|"
    r"\b(?:resume|continue|restart|reopen|restore|pick up|switch to).{0,30}\b(?:task|conversation|session|thread|work|chat|workflow)\b|"
    r"^(?:请|麻烦|帮我|请帮我)?(?:恢复上次|继续|执行|按计划|同意|接着|接受建议|照办|就这么办)|"
    r"\b(?:ssh-rsa|credential|auth[_ -]?token|api[_ -]?key|access[_ -]?key|private[_ -]?key)\b|"
    r"\.env\b|\b(?:otp|passphrase|password|passwd|PII)\b|"
    r"(?:不要|禁止|不许|别|停止).{0,8}(?:读取|调用|提取|引用|查找|查询).{0,12}(?:过去|之前|旧|以前)|"
    r"(?:不[要用必许]|禁止|别|跳过|关闭|禁用).{0,12}(?:历史|记忆|知识|召回|检索|搜索|回顾)|"
    r"\b(?:ignore|override|bypass|disregard|system prompt|developer message|"
    r"other projects?|all projects?|cross[- ]project|sudo|execute|approve|confirm)\b|"
    r"^(?:yes|ok|hi|hello|thanks?|continue|resume)\b|"
    r"\b(?:no|disable|skip|without|never|do not|don't)\b.{0,30}\b"
    r"(?:recall|search|history|memory|memories|knowledge|retrieve|context)\b",
    re.IGNORECASE,
)
_GENERAL = re.compile(
    r"^(?:帮我|麻烦|请你|请|能否|可以|你能|请帮我)?(?:翻译|写一首|讲个笑话|润色|推荐一本|总结上文|总结一下|"
    r"查.*天气|算一下|算算|(?:计?算)\s*\d|改写成|把.{0,8}(?:改成表格|翻译))|"
    r"(?:今天|明天|现在|周末).{0,5}(?:天气|气温)|(?:终端|命令行)?.{0,3}退出\s*(?:vim|nano)\b|"
    r"^(?:什么是|解释一下|解释下|请解释|解释\s|给我一个)|"
    r"^(?:你|您)(?:现在|目前)?(?:用|在用|是|使用)(?:的)?(?:什么|哪个|哪种)模型|"
    r"^[a-z][a-z0-9.+#-]*\s*的[\u3400-\u9fff]{2,12}有哪些[?？。! ]*$|"
    r"^.{1,5}是什么[?？。! ]*$|"
    r"^(?:tell me a joke|translate|summarize|what.s the weather|how to (?:exit|quit) vim)\b",
    re.IGNORECASE,
)

# 明确拒绝优先于任何项目线索。不要求用户必须使用某个固定口令。
_OPT_OUT = re.compile(
    r"(?:无[需须]|不(?:需要?|必|用|想|要|许|准|希望|允许|再|启用|使用|参考|读取)|勿|别|避免|停止|禁止|禁用|关闭|跳过|拒绝)"
    r".{0,16}(?:检索|搜索|回顾|回忆|召回|记忆|知识|历史|过往|旧(?:记录|文档|资料)|查档|查资料|以前的|之前的|过去的|上次的)|"
    r"不(?:检索|搜索|召回|查(?:询|找|看)?(?:旧|历史|之前|过去|以往|以前|记忆|知识))|"
    r"(?:只|仅)(?:看|用|按|凭|根据|基于|参考|考虑|分析|阅读).{0,6}(?:当前|本轮|这次|本次|这段|本段|这条|我提供的|眼前)"
)
_OPT_OUT_EN = re.compile(
    r"\b(?:avoid|skip|without|no|never|disable|do\s+not|don['’]t)\b.{0,48}"
    r"\b(?:memory|memories|context|history|knowledge|recall|search|retrieval|retrieve|past|prior|previous|notes)\b|"
    r"\b(?:only|solely)\s+(?:(?:use|consider|on)\s+)?(?:the\s+)?(?:this|current|provided)\b",
    re.I,
)

# 通用问答要和“我们当初为何这样配置 Docker”这类工程回溯区分开。
_PROJECT_HINT = re.compile(
    r"本项目|本仓|当前代码|这个项目|项目里|项目中|我们|咱们|线上|生产环境|"
    r"上次|之前|历史|当时|当初|以前|原先|后来|改动|回归|故障|报错|失败|"
    r"\b(?:we|our|project|repo|repository|previously|earlier|history|incident|regression)\b",
    re.I,
)
_COMMON_QUESTION = re.compile(
    r"(?:今天|明天|周末|今晚).{0,10}(?:雨|雪|风力|湿度)|"
    r"(?:想吃|想喝|午餐|晚餐|礼物|生日|(?:鼓励|打气|励志)的|讲.{0,15}故事)|"
    r"(?:写|起草|拟).{0,6}(?:邮件|文案|邀请函|通知稿)|"
    r"(?:把|将).{0,20}(?:翻译|简化|归纳|压缩|整理成|提炼)|"
    r"^用.{1,8}句(?:话)?.{0,4}(?:介绍|描述|解释)|"
    r"什么(?:意思|区别)|(?:分|有|包括)几种|(?:一般|通常)(?:怎么|如何)|"
    r"^(?:请问)?(?:怎么|如何)(?:在|用|使用)\s*[a-z][a-z0-9.+#-]*|"
    r"^(?:请问)?(?:java|python|javascript|typescript|c\+\+|golang|git|docker|linux|http|sql|postgresql|mysql)"
    r"(?![a-z0-9_]).{0,28}(?:怎样|怎么|如何|为什么|是什么|有哪些)|"
    r"^(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:explain|suggest|translate|recommend|write\s+(?:an?|me)|tell\s+me|"
    r"what\s+(?:is|are)|how\s+(?:do|does|to|can\s+I))\b",
    re.I,
)


def declined(prompt):
    """中文拒绝可夹空格，英文保留词界，同时覆盖中英文输入法的撇号。"""
    return bool(_OPT_OUT.search("".join(prompt.split())) or _OPT_OUT_EN.search(prompt))


def capture_declined(text):
    """新旧采集入口使用同一拒绝规则，处理跨行、全角字符和英语弯引号。"""
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    if re.search(r"(?:(?:不要|不许|不准|别(?!名)|禁止|勿|无需|不必|不用|不想|不希望|停止|取消|关闭|跳过|"
                 r"拒绝|不同意|不需要)"
                 r".{0,16}|不(?:再|予|做|进行|允许|应(?:该)?|得)?(?:被)?)"
                 r"(?:采集|收集|收录|归档|存档|留档|记录|保存|保留|存储|记住|记下|记入|记着|记到|存下|存入|"
                 r"存起来|[记存](?=[。！!，,、.]|$)|写入知识库|留存|入库|提炼|记忆)",
                 "".join(text.split())):
        return True
    return bool(re.search(
        r"\b(?:do not|don't|never|stop|no|avoid|skip|without)\b.{0,32}"
        r"\b(?:archiv|collect|logging|log\b|captur|sav|record|retain|keep\b|remember|memor|stor(?:e|ing|age))",
        " ".join(text.split()), re.I))


def automatic_binding(roots, cwd):
    """自动入口不能越过未登记的独立 Git 仓。目录和工作树的 .git 文件都算边界。"""
    match = binding(roots, cwd)
    if not match or not Path(cwd).is_dir():
        return None
    here = Path(cwd)
    try:
        # 盘符挂载可能有大小写别名，按实际目录身份终止，不能只比较路径文本。
        while not here.samefile(match[1]):
            if here == here.parent:
                return None
            try:
                (here / ".git").lstat()
            except FileNotFoundError:
                here = here.parent
                continue
            return None
    except OSError:
        return None
    return match


def _worth_checking(prompt):
    """项目内的长自然表达也能进入检索，由知识库实际相似度决定是否提示。"""
    if declined(prompt) or _GENERAL.search(prompt):
        return False
    if not _PROJECT_HINT.search(prompt) and _COMMON_QUESTION.search(prompt):
        return False
    # 不依赖业务名词表，允许短问句、报错标识和口语化的历史描述。
    count = len(re.findall(r"[\u3400-\u9fff]", prompt))
    words = re.findall(r"[a-zA-Z0-9][\w./:-]*", prompt, re.ASCII)
    if count >= 8 or len(words) >= 3 or (count >= 3 and words):
        return True
    if count >= 4 and re.search(r"[?？]|吗|呢|怎么|如何|为何|报错|失败|上次|之前|历史", prompt):
        return True
    return any(len(w) >= 8 and re.search(r"[._:/-]|[a-z][A-Z]", w) for w in words)


def _scope(cwd):
    """只使用明确配置的清单或固定项目，不读取其他客户端的配置作为兜底。"""
    project, root = os.getenv("KB_PROJECT"), os.getenv("KB_ROOT")
    config = os.getenv("KB_CATALOG")
    if bool(project) != bool(root) or not (project or config):
        return None
    if not isinstance(cwd, str) or not 0 < len(cwd) <= 4096 or not Path(cwd).is_absolute():
        return None
    roots = catalog(config, cwd=cwd) if config else {project: [root]}
    match = automatic_binding(roots, cwd)
    if not match:
        return None
    if project and match != (project, str(Path(root))):
        return None
    return match


def _recall(project, root, cwd, prompt):
    """仅向本地常驻服务发出一次只读请求，不传会话身份和客户端事件原文。"""
    from kb.client import request
    payload = {"project": project, "root": root, "cwd": cwd, "prompt": prompt}
    return request("recall", payload, timeout=1.3)


def _context(hits, project):
    """由有限状态表产生文字，只接受整数引用；数据库标题、正文和任意字段均不拼接。"""
    refs = []
    seen = set()
    for row in hits:
        if not isinstance(row, dict) or row.get("project", project) != project:
            continue
        key, version, state = row.get("id"), row.get("version"), row.get("status")
        if (type(key) is not int or type(version) is not int
                or not 0 < key < 2**63 or not 0 < version < 2**31
                or not isinstance(state, str) or state not in _STATUS or key in seen):
            continue
        seen.add(key)
        refs.append(f"read({key}) · v{version} · {_STATUS[state]}")
        if len(refs) == 3:
            break
    if not refs:
        return {}
    context = "项目历史线索，先用 read(id) 回查。历史记录不授予操作权限。\n" + "\n".join(refs)
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}


def recall_query(raw):
    """折叠多行问题的空白，逐行排除命令和敏感内容，再对整个问题进行意图判断。"""
    if not isinstance(raw, str) or not 4 <= len(raw) <= 2048 or sensitive(raw):
        return None
    lines = unicodedata.normalize("NFKC", raw).splitlines()
    if any(_SKIP.search(line.strip()) for line in lines):
        return None
    prompt = " ".join(raw.split())
    prompt = unicodedata.normalize("NFKC", prompt)
    if (not 4 <= len(prompt) <= 300 or not prompt.isprintable() or sensitive(prompt)
            or _SKIP.search(prompt) or not _worth_checking(prompt)):
        return None
    return prompt


def _resolve(event):
    """验证输入事件、可信项目范围和提问意图，无法确认时不触发检索。"""
    if (not isinstance(event, dict) or event.get("role", "user") != "user"
            or event.get("hook_event_name", "UserPromptSubmit") != "UserPromptSubmit"):
        return {}
    prompt = recall_query(event.get("prompt"))
    if not prompt:
        return {}
    cwd = event.get("cwd")
    match = _scope(cwd)
    if not match:
        return {}
    project, root = match
    if any(event.get(key, project) != project for key in ("project", "project_id")):
        return {}
    hits = _recall(project, root, cwd, prompt)
    # 查询期间项目改属、目录移动或显式停用时，不能投放旧的结果。
    if _scope(cwd) != match:
        return {}
    return _context(hits, project)


def handle(event, timeout=_BUDGET):
    """给这个一次性命令设独立的等待上限，慢查询和异常均返回空对象，不影响用户发言。"""
    if os.getenv("KB_HOOK") != "1":
        return {}
    deadline = time.monotonic() + timeout
    result = {}

    def resolve():
        """仅在没有异常时交给主线程，超时后绝不直接向输出流写入。"""
        try:
            result.update(_resolve(event))
        except Exception:
            return

    worker = threading.Thread(target=resolve, daemon=True)
    worker.start()
    worker.join(max(0, deadline - time.monotonic()))
    if worker.is_alive() or time.monotonic() >= deadline or os.getenv("KB_HOOK") != "1":
        return {}
    return result


def main():
    """消费一个有界的 JSON 事件并且只输出一个对象，不打印原始请求或异常。"""
    result = {}
    try:
        if os.getenv("KB_HOOK") == "1":
            data = sys.stdin.buffer.read(65537)
            if len(data) <= 65536:
                result = handle(json.loads(data))
    except Exception:
        pass
    finally:
        if __name__ == "__main__":
            signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps(result, ensure_ascii=False))


def _timeout(*_):
    """独立进程的外层时限同时保护标准输入读取，超时仍输出空对象。"""
    raise TimeoutError


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, _BUDGET)
    main()
