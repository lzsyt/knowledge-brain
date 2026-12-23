"""保留可重复查询的示例项目，两项合成决策对应一次带理由的替代。"""
import json
from pathlib import Path

from kb.api import Brain


def main():
    """第二次运行沿用现有记录，不重复确认，不改动用户编辑的示例文件。"""
    b = Brain("example", Path("examples"))
    topic = "outbox"
    history = b.history(topic)
    if not history:
        original = b.remember(topic, "消息投递旧规则", "每次业务操作后直接向下游同步发起一次请求。")
        b.review(original["id"], "confirm", "早期单节点，无需缓冲。")
        newer = b.remember(topic, "消息队列与事务发件箱",
                           "短暂离线会导致同步投递失败。先提交本地发件箱，再由队列重试，消费者按事件编号去重。",
                           path="delivery.ini", start=2, end=2)
        b.review(newer["id"], "confirm", "离线回放通过，改用可恢复的异步投递。",
                 replaces=original["id"])
        history = b.history(topic)
    assert len(history) == 2
    hits = b.search("当时为什么使用消息队列？")
    print(json.dumps({"project": b.project, "encoder": hits["encoder"],
                      "history": [{"id": item["id"], "title": item["title"], "status": item["status"],
                                   "version": item["version"], "reviews": item["reviews"],
                                   "verification": item["verification"]["status"]} for item in history],
                      "hits": [r["ref"] for r in hits["hits"]]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
