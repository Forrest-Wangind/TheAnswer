# -*- coding: utf-8 -*-
"""具象化意图历史：storage 层回归测试（隔离目录，不污染真实 data/sessions）。

可直接运行： python3 tests/test_history.py
验证：会话保存字段、按时间倒序摘要、摘要截断、删除、清空、非法 sid 防路径越界。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import storage  # noqa: E402


def check(name, cond):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
    return bool(cond)


def main():
    real = storage.SESSIONS_DIR
    tmp = ROOT / "tests" / "results" / "_isolated_sessions"
    tmp.mkdir(parents=True, exist_ok=True)
    storage.SESSIONS_DIR = tmp
    ok = True
    try:
        for f in tmp.glob("*.json"):
            f.unlink()

        # 1) 保存：字段与语言决策落盘
        sid = storage.save_session({
            "question": "教孩子用英语打招呼", "route": "ai_auto",
            "intent": {"concretized": "面向6岁的孩子，用『Hello』打招呼" + "长" * 200,
                       "evidence": {"matched_card_id": "c1"}, "skipped": False},
            "answer": "Hello!" * 80, "backend": "deepseek",
            "domain": "英语", "answer_language": "english",
            "language_decision": {"configured": "english", "language": "english",
                                  "downgraded": False, "domain": "英语", "reason": "ok"},
        })
        got = storage.get_session(sid)
        ok &= check("会话按 id 可取回", got is not None)
        ok &= check("语言决策已落盘", got.get("language_decision", {}).get("language") == "english")

        # 2) 摘要：按时间倒序 + 长文本截断 + 字段映射
        storage.save_session({"question": "更早的问题", "route": "fallback",
                              "intent": {}, "created_at": "2020-01-01T00:00:00"})
        items = storage.list_sessions()
        ok &= check("列表条数=2", len(items) == 2)
        ok &= check("按时间倒序（新会话在前）", items[0]["session_id"] == sid)
        ok &= check("摘要截断长意图", items[0]["concretized_preview"].endswith("…"))
        ok &= check("摘要含卡片 id", items[0]["card_id"] == "c1")
        ok &= check("摘要含生效语言", items[0]["answer_language"] == "english")
        ok &= check("摘要含学科", items[0]["domain"] == "英语")

        # 3) 安全校验：非法 sid 拒绝
        try:
            storage.get_session("../etc/passwd")
            ok &= check("非法 session_id 被拒绝", False)
        except ValueError:
            ok &= check("非法 session_id 被拒绝", True)

        # 4) 删除
        ok &= check("删除存在的会话", storage.delete_session(sid) is True)
        ok &= check("重复删除返回 False", storage.delete_session(sid) is False)
        ok &= check("删除后列表=1", len(storage.list_sessions()) == 1)

        # 5) 清空
        n = storage.clear_sessions()
        ok &= check("清空返回条数=1", n == 1)
        ok &= check("清空后列表为空", storage.list_sessions() == [])
    finally:
        storage.SESSIONS_DIR = real
        for f in tmp.glob("*.json"):
            f.unlink()
        try:
            tmp.rmdir()
        except Exception:
            pass

    print(f"\n[history] {'ALL PASS' if ok else 'HAS FAILURES'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
