# -*- coding: utf-8 -*-
"""单卡删除：card_store 层回归测试（隔离库文件，不污染真实 data/cards.json）。

可直接运行： python3 tests/test_card_delete.py
验证：删除存在卡、删除不存在、非法 card_id 防越界、原子写入与其余卡不变。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import card_store  # noqa: E402


def check(name, cond):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
    return bool(cond)


def main():
    real = card_store.LIB_PATH
    tmp = ROOT / "tests" / "results" / "_isolated_cards.json"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    card_store.LIB_PATH = tmp
    ok = True
    try:
        # 构造隔离库：3 张卡
        seed = {"meta": {"isolated": True}, "cards": [
            {"card_id": "cAAA1111", "word": "king", "word_zh": "国王",
             "domain": "英语", "hook_one_liner": "狮子戴王冠", "confirmed": True},
            {"card_id": "cBBB2222", "word": "apple", "word_zh": "苹果",
             "domain": "英语", "hook_one_liner": "红苹果", "confirmed": True},
            {"card_id": "cCCC3333", "word": "杠杆", "word_zh": "杠杆",
             "domain": "物理", "hook_one_liner": "跷跷板", "confirmed": True},
        ]}
        tmp.write_text(json.dumps(seed, ensure_ascii=False, indent=2), encoding="utf-8")

        # 1) 删除存在卡
        removed = card_store.delete_card("cBBB2222")
        ok &= check("删除存在卡返回该卡", bool(removed) and removed.get("word") == "apple")
        after = json.loads(tmp.read_text(encoding="utf-8"))
        ids = [c["card_id"] for c in after["cards"]]
        ok &= check("删除后该卡不在库", "cBBB2222" not in ids)
        ok &= check("其余卡完整保留", ids == ["cAAA1111", "cCCC3333"])
        ok &= check("meta 未被破坏", after.get("meta", {}).get("isolated") is True)

        # 2) 删除不存在卡
        ok &= check("删除不存在卡返回 None", card_store.delete_card("cZZZ9999") is None)
        ok &= check("删除不存在后库不变", len(card_store.all_cards()) == 2)

        # 3) 非法 card_id（路径越界 / 空 / 非字符串）
        for bad in ("../../etc", "", "bad id!", None, "x" * 65):
            ok &= check(f"非法 card_id {bad!r} 被拒", card_store.delete_card(bad) is None)
        ok &= check("非法 id 后库仍完整", len(card_store.all_cards()) == 2)

        # 4) 删除最后一张后 stats 归零
        card_store.delete_card("cAAA1111")
        card_store.delete_card("cCCC3333")
        ok &= check("删空后库为 0", card_store.stats()["count"] == 0)
    finally:
        card_store.LIB_PATH = real
        if tmp.exists():
            tmp.unlink()
    print(f"\n[card-delete] {'ALL PASS' if ok else 'HAS FAILURES'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
