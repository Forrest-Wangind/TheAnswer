# -*- coding: utf-8 -*-
"""卡片详情/编辑/删除：存储层回归测试（隔离库文件，不污染真实数据）。

可直接运行： python3 tests/test_card_edit.py
验证：
- 入库卡 update_card：字段更新、数组字符串规范化、confidence 钳制、白名单外字段不改、元数据保留、非法 id。
- 暂存卡 get/update/delete：详情读取、适配度规范化、删除、非法 id。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import card_store, card_lab  # noqa: E402

ok = True


def check(name, cond):
    global ok
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
    ok = ok and bool(cond)


def main():
    real_lib, real_stage = card_store.LIB_PATH, card_lab.STAGING_PATH
    tmp_lib = ROOT / "tests" / "results" / "_isolated_edit_cards.json"
    tmp_stage = ROOT / "tests" / "results" / "_isolated_edit_staging.json"
    tmp_lib.parent.mkdir(parents=True, exist_ok=True)
    card_store.LIB_PATH, card_lab.STAGING_PATH = tmp_lib, tmp_stage
    try:
        # ===== 入库卡 =====
        lib_seed = {"meta": {}, "cards": [{
            "card_id": "cEDIT001", "word": "king", "word_zh": "国王", "domain": "英语",
            "hook_one_liner": "旧钩子", "teaching_beats": ["旧1"], "confidence": 0.5,
            "source": "ai", "confirmed": True, "used_count": 3, "created_at": "2026-01-01T00:00:00",
        }]}
        tmp_lib.write_text(json.dumps(lib_seed, ensure_ascii=False), encoding="utf-8")

        r = card_store.update_card("cEDIT001", {
            "word_zh": "国王(改)", "teaching_beats": "第一步\n第二步,第三步",
            "confidence": 5, "source": "hacked", "used_count": 999,
        })
        check("更新返回卡片", r is not None and r.get("word_zh") == "国王(改)")
        check("数组字符串按换行/逗号切分", r.get("teaching_beats") == ["第一步", "第二步", "第三步"])
        check("confidence 钳制到 1.0", r.get("confidence") == 1.0)
        check("白名单外 source 未改", r.get("source") == "ai")
        check("白名单外 used_count 未改", r.get("used_count") == 3)
        check("created_at 元数据保留", r.get("created_at") == "2026-01-01T00:00:00")
        check("更新写入 updated_at", bool(r.get("updated_at")))
        check("磁盘持久化", json.loads(tmp_lib.read_text(encoding="utf-8"))["cards"][0]["word_zh"] == "国王(改)")
        check("更新不存在卡返回 None", card_store.update_card("cNOPE999", {"word": "x"}) is None)
        check("非法 id 被拒", card_store.update_card("../../etc", {"word": "x"}) is None)

        # ===== 暂存卡 =====
        stage_seed = {"meta": {}, "cards": [{
            "card_id": "labEDIT01", "word": "champion", "word_zh": "冠军", "domain": "英语",
            "hook_one_liner": "旧钩子", "status": "staged", "confidence": 0.7,
            "audience_fit": {"is_universal": False, "age_bands": ["5-6"], "genders": ["男"], "interests": [], "reason": "旧"},
        }]}
        tmp_stage.write_text(json.dumps(stage_seed, ensure_ascii=False), encoding="utf-8")

        got = card_lab.get_staged_card("labEDIT01")
        check("暂存卡详情可读", got is not None and got.get("word") == "champion")
        check("暂存卡详情不存在返回 None", card_lab.get_staged_card("labNOPE9") is None)
        check("暂存卡详情非法 id 被拒", card_lab.get_staged_card("../x") is None)

        ru = card_lab.update_staged_card("labEDIT01", {
            "hook_one_liner": "新钩子", "teaching_beats": "甲\n乙",
            "audience_fit": {"is_universal": True, "age_bands": "5-6, 7-8", "genders": "", "interests": "动物,运动", "reason": "新理由"},
            "status": "hacked",
        })
        check("暂存卡更新返回卡片", ru is not None and ru.get("hook_one_liner") == "新钩子")
        check("暂存卡数组规范化", ru.get("teaching_beats") == ["甲", "乙"])
        fit = ru.get("audience_fit", {})
        check("适配度 is_universal 布尔化", fit.get("is_universal") is True)
        check("适配度 age_bands 切分", fit.get("age_bands") == ["5-6", "7-8"])
        check("适配度 interests 切分", fit.get("interests") == ["动物", "运动"])
        check("适配度 genders 空串切空列表", fit.get("genders") == [])
        check("白名单外 status 未改", ru.get("status") == "staged")

        rm = card_lab.delete_staged_card("labEDIT01")
        check("暂存卡删除返回被删卡", rm is not None and rm.get("word") == "champion")
        check("暂存卡删除后列表空", card_lab.staged_cards() == [])
        check("暂存卡重复删除返回 None", card_lab.delete_staged_card("labEDIT01") is None)
        check("暂存卡删除非法 id 被拒", card_lab.delete_staged_card("../x") is None)
    finally:
        card_store.LIB_PATH, card_lab.STAGING_PATH = real_lib, real_stage
        for f in (tmp_lib, tmp_stage):
            if f.exists():
                f.unlink()
    print(f"\n[card-edit] {'ALL PASS' if ok else 'HAS FAILURES'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
