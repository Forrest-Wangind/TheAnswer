# -*- coding: utf-8 -*-
"""抽象概念可视化告警回归测试（离线、零 token）。

源自用户反馈：卡片 g624a6f95 讲"狮子是百兽之王"，画面只写"狮子站在高处、
小动物围观"，缺少"狮子戴王冠"这类看得见的标志物/动作，孩子难以理解。
本测试验证：
1) 生成提示词已包含"抽象概念可视化铁律"（两处）；
2) check_visual_marker 对缺标志物的抽象称号卡告警；
3) 补上王冠/动作后不再告警；
4) 非称号概念、无画面但非称号概念不误伤；
5) 真实问题卡片 g624a6f95 能被识别。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import card_generator as cg
from server import card_lab
from server import engine
from server import backends

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def main():
    print("== 1. 提示词含抽象概念可视化铁律 ==")
    _, u = None, None
    # 冷启动 build_messages
    msgs = cg.build_messages(
        {"domain": "英语", "audience": {"age_band": "5-6", "gender": "女"}},
        "生成一段有关国王的英文视频",
    )
    sys_prompt = msgs[0]["content"] + msgs[1]["content"]
    check("card_generator 提示词含可视化铁律", "抽象概念可视化铁律" in sys_prompt)
    check("card_generator 提示词含戴金王冠示例", "戴上一顶金王冠" in sys_prompt)
    check("card_generator 字段说明含站位暗示禁令", "站位暗示" in sys_prompt)
    check("card_lab 提示词含可视化铁律", "抽象概念可视化铁律" in card_lab._GEN_SYSTEM)
    check("card_lab 提示词含戴金王冠示例", "戴上一顶金王冠" in card_lab._GEN_SYSTEM)

    print("== 2. 缺标志物 → 告警 ==")
    bad = {
        "word": "king", "word_zh": "国王",
        "hook_one_liner": "草原上的狮子是动物里的王",
        "story_scene": "一只金色鬃毛的狮子站在草原高处，小动物们围在下面抬头看它。",
        "teaching_beats": ["先看狮子问谁最厉害", "引出百兽之王", "迁移到king国王"],
    }
    w = cg.check_visual_marker(bad)
    check("抽象称号+站位暗示 → 告警", bool(w), f"got={w}")

    print("== 3. 补上标志物 → 不告警 ==")
    good = dict(bad)
    good["story_scene"] = "狮子头戴金色王冠坐在王座上，小动物们围拢低头行礼。"
    check("补王冠+行礼 → 不告警", cg.check_visual_marker(good) is None)

    print("== 4. 不误伤 ==")
    check("普通概念(苹果)不告警",
          cg.check_visual_marker({"word": "apple", "word_zh": "苹果", "story_scene": "桌上一个红苹果"}) is None)
    check("称号概念但画面有奖杯 → 不告警",
          cg.check_visual_marker({"word": "第一", "word_zh": "冠军",
                                  "story_scene": "小朋友高举奖杯，大家欢呼"}) is None)

    print("== 5. 真实问题卡片 g624a6f95 被识别 ==")
    data = json.loads((ROOT / "data" / "cards.json").read_text(encoding="utf-8"))
    cards = data if isinstance(data, list) else data.get("cards", [])
    target = next((c for c in cards if c.get("card_id") == "g624a6f95"), None)
    check("g624a6f95 存在", target is not None)
    if target:
        story = str(target.get("story_scene", ""))
        beats = " ".join(target.get("teaching_beats") or [])
        check("g624a6f95 画面已含王冠", "王冠" in story)
        check("g624a6f95 节拍已含行礼", "行礼" in beats)
        check("g624a6f95 修复后不再命中告警", cg.check_visual_marker(target) is None)

    print("== 6. concretized 补「特写镜头 + 视觉焦点」==")
    king_card = {
        "card_id": "test_king", "word": "king", "word_zh": "国王",
        "anchor": "草原上戴金王冠的狮子（百兽之王）",
        "hook_one_liner": "草原上的狮子是动物里的王，人的王国里最厉害的人就叫 king。",
        "sentence_pattern": "The lion is the king of the animals.",
        "story_scene": "一只狮子头戴闪亮的金王冠，端坐在王座上，小动物们低头行礼。",
        "teaching_beats": ["看王冠", "这就是百兽之王", "迁移到人：king 就是国王"],
    }
    enriched = {"audience": {"age_years": 14, "age_band": "13-15", "gender": "女"}, "domain": "英语"}
    res = engine.concretize("生成一段关于国王的英文视频", enriched, card=king_card, card_source="library")
    text = res["concretized"]
    check("国王卡 concretized 含镜头重点", "镜头重点" in text)
    check("国王卡 concretized 含特写镜头", "特写镜头" in text)
    check("国王卡 concretized 含视觉焦点", "视觉焦点" in text)
    check("concretized 只用泛化标志物引导", "能体现这个概念的标志物" in text)
    check("concretized 不再写死具体物件(金王冠)", "给金王冠" not in text)
    check("concretized 不再写死具体物件(奖杯)", "给奖杯" not in text)
    check("镜头重点不强调闪闪发光", "闪闪发光" not in text)
    check("镜头重点不强调近距离", "近距离" not in text)
    # 冠军卡：concretized 与国王卡用同一句泛化引导（不再出现词表中的物件）
    champ_card = dict(king_card)
    champ_card.update({"card_id": "test_champ", "word": "第一", "word_zh": "冠军",
                       "story_scene": "小朋友高举奖杯，大家欢呼",
                       "teaching_beats": ["看奖杯", "这就是第一名", "迁移到 champion"]})
    champ_text = engine.concretize("生成一段关于第一名的视频", enriched, card=champ_card,
                                   card_source="library")["concretized"]
    check("冠军卡也用泛化引导(不写死奖杯)", "给奖杯" not in champ_text)
    check("冠军卡同样带镜头重点", "镜头重点" in champ_text)
    apple_card = {"card_id": "t_apple", "word": "apple", "word_zh": "苹果",
                  "anchor": "桌上的红苹果", "hook_one_liner": "红红的苹果",
                  "sentence_pattern": "This is an apple.", "story_scene": "桌上放着一个红苹果"}
    apple_text = engine.concretize("生成一段关于苹果的视频",
                                   {"audience": {"age_years": 6, "age_band": "5-6", "gender": "女"}, "domain": "生活常识"},
                                   card=apple_card, card_source="library")["concretized"]
    check("普通概念(苹果)同样带镜头重点", "镜头重点" in apple_text)
    # 杠杆卡（原理类概念，非称号）：这是本次去门控的核心回归
    lever_card = {"card_id": "t_lever", "word": "lever", "word_zh": "杠杆",
                  "anchor": "公园里的跷跷板", "hook_one_liner": "跷跷板就是一根会翘的棍子",
                  "sentence_pattern": "A seesaw is a lever.",
                  "story_scene": "公园里一块彩色跷跷板，中间有一个圆圆的支点"}
    lever_enriched = {"audience": {"age_years": 5, "age_band": "5-6", "gender": "女"}, "domain": "科学"}
    lever_text = engine.concretize("生成一段讲述杠杆原理的视频", lever_enriched,
                                   card=lever_card, card_source="library")["concretized"]
    check("杠杆卡(原理概念)带镜头重点", "镜头重点" in lever_text)
    check("杠杆卡镜头重点为泛化引导", "能体现这个概念的标志物" in lever_text)

    print("== 7. 交付提示词改写：让 AI 从 brief 画面写出特写镜头 ==")
    msgs = backends.build_delivery_messages(
        {"concretized": text, "card": king_card, "detected": {"target_word": "king"}},
        question="生成一段关于国王的英文视频", enriched=enriched)
    system = msgs[0]["content"]
    check("英文交付 system 含 CLOSE-UP", "CLOSE-UP" in system)
    check("英文交付 system 含 FOCAL POINT", "FOCAL POINT" in system)
    check("改写规则要求 AI 把特写写进 Visual scene", "WRITE IT INTO your Visual scene" in system)
    check("改写规则要求 AI 从 brief 画面识别标志物", "identify the concrete object" in system and "from the brief" in system)
    check("改写规则明确不照抄固定词表", "do not copy any fixed word list" in system)
    check("英文交付 system 不再强制 shining", "shining and visually" not in system)
    check("英文交付 system 不再强制 near shot", "a tight, near shot" not in system)
    check("改写规则不再限定 status/rank 概念", "status/rank/superlative" not in system)
    check("改写规则不再限定 king/leader/champion", "if the concept is a king/leader/champion" not in system)
    # 杠杆的交付提示词：规则对非称号概念同样要求特写
    lever_msgs = backends.build_delivery_messages(
        {"concretized": lever_text, "card": lever_card, "detected": {"target_word": "lever"}},
        question="生成一段讲述杠杆原理的视频", enriched=lever_enriched)
    check("杠杆交付 system 含 CLOSE-UP", "CLOSE-UP" in lever_msgs[0]["content"])
    fb = backends.english_delivery_fallback(
        {"card": king_card, "detected": {"target_word": "king"}}, enriched)
    check("兜底模板含 CLOSE-UP", "CLOSE-UP" in fb)
    check("兜底模板含 FOCAL POINT", "FOCAL POINT" in fb)
    fb_visual = next((l for l in fb.splitlines() if l.startswith("Visual scene")), "")
    check("兜底用泛化特写(不挖具体物件)", "clear marker of" in fb_visual)
    check("兜底硬编码 shining CROWN 已去除", "a shining golden CROWN" not in fb)
    check("兜底模板仍为纯英文", not backends.contains_cjk(fb))
    # 普通概念(苹果)兜底 Visual scene 同样含泛化特写（去门控后统一）
    apple_fb = backends.english_delivery_fallback(
        {"card": apple_card, "detected": {"target_word": "apple"}},
        {"audience": {"age_years": 6, "age_band": "5-6", "gender": "女"}})
    apple_visual = next((l for l in apple_fb.splitlines() if l.startswith("Visual scene")), "")
    check("苹果兜底 Visual scene 含 CLOSE-UP", "CLOSE-UP" in apple_visual)
    check("苹果兜底 Hard constraints 不再限定称号", "for a king/leader/champion" not in apple_fb)
    # 杠杆兜底同样有特写（本次问题场景）
    lever_fb = backends.english_delivery_fallback(
        {"card": lever_card, "detected": {"target_word": "lever"}}, lever_enriched)
    check("杠杆兜底为纯英文", not backends.contains_cjk(lever_fb))
    check("杠杆兜底 CLOSE-UP 不挖具体物件", 'clear marker of "lever"' in lever_fb)

    print("== 8. close_up_shot 特写镜头字段：上游 AI 生成 → engine 组装 → 交付提示词 ==")
    check("card_generator 字段说明含 close_up_shot", "close_up_shot" in cg.CARD_FIELDS_NOTE)
    check("card_generator 提示词要求特写镜头字段", "特写镜头字段" in sys_prompt)
    check("card_lab 字段说明含 close_up_shot", "close_up_shot" in card_lab._GEN_SYSTEM)
    check("card_lab 提示词要求特写镜头字段", "特写镜头字段" in card_lab._GEN_SYSTEM)
    # parse_cards：保留 close_up_shot、做版权净化、缺字段时补空并告警
    raw = json.dumps({
        "assessment": "测试评估",
        "cards": [
            {"word": "king", "word_zh": "国王", "anchor": "狮子",
             "hook_one_liner": "狮子是王", "story_scene": "狮子戴金王冠，小动物行礼",
             "close_up_shot": "艾莎头上的金王冠特写，三只尖角", "confidence": 0.9},
            {"word": "apple", "word_zh": "苹果", "anchor": "红苹果",
             "hook_one_liner": "红红的苹果", "story_scene": "桌上一个红苹果", "confidence": 0.5},
        ],
    }, ensure_ascii=False)
    parsed, pw = cg.parse_cards(raw)
    by_word = {c["word"]: c for c in parsed}
    check("parse_cards 保留 close_up_shot", "金王冠特写" in by_word["king"]["close_up_shot"])
    check("parse_cards 对 close_up_shot 做版权净化", "艾莎" not in by_word["king"]["close_up_shot"])
    check("parse_cards 缺 close_up_shot 时补空串", by_word["apple"]["close_up_shot"] == "")
    check("parse_cards 缺 close_up_shot 显式告警",
          any("close_up_shot" in w for w in pw), f"warnings={pw}")
    # Mock 生成器也带该字段
    mock = cg.MockCardGenerator().generate(
        {"domain": "英语", "audience": {"age_band": "5-6"}}, "讲讲国王", {"target_word": "king"})
    check("MockCardGenerator 产出 close_up_shot",
          all(c.get("close_up_shot") for c in mock["cards"]))

    # engine：有 close_up_shot → 直接点名特写，不再用笼统措辞
    card_cu = dict(king_card)
    card_cu["close_up_shot"] = "狮子头顶那顶镶宝石的金王冠特写：三只尖角，狮子一低头王冠轻轻晃动"
    res_cu = engine.concretize("生成一段关于国王的英文视频", enriched, card=card_cu, card_source="library")
    text_cu = res_cu["concretized"]
    check("有 close_up_shot 时 concretized 点名特写内容", card_cu["close_up_shot"] in text_cu)
    check("特写镜头以『镜头重点（特写镜头）』组装", "镜头重点（特写镜头）：" in text_cu)
    check("有 close_up_shot 时不再用泛化措辞", "能体现这个概念的标志物" not in text_cu)
    check("evidence 记录 close_up_shot", res_cu["evidence"].get("close_up_shot") == card_cu["close_up_shot"])
    check("有 close_up_shot 时不再产生缺字段告警",
          not any("close_up_shot" in w for w in res_cu["warnings"]), f"warnings={res_cu['warnings']}")
    # 旧卡缺 close_up_shot → 泛化兜底 + 显式告警，不静默
    check("旧卡缺 close_up_shot 时泛化兜底", "能体现这个概念的标志物" in text)
    check("旧卡缺 close_up_shot 时显式告警",
          any("close_up_shot" in w for w in res["warnings"]), f"warnings={res['warnings']}")
    check("旧卡 evidence.close_up_shot 为空", res["evidence"].get("close_up_shot") is None)

    # 交付提示词：把 close_up_shot 明确传给改写 AI，并优先采用
    msgs_cu = backends.build_delivery_messages(
        {"concretized": text_cu, "card": card_cu, "detected": {"target_word": "king"}},
        question="生成一段关于国王的英文视频", enriched=enriched)
    sys_cu = msgs_cu[0]["content"]
    user_cu = msgs_cu[1]["content"]
    check("英文交付 user 含 Close-up shot field", "Close-up shot field" in user_cu)
    check("英文交付 user 带入 close_up_shot 原文", card_cu["close_up_shot"] in user_cu)
    check("英文交付 system 要求优先用 brief 的特写描述",
          "brief carries an explicit CLOSE-UP SHOT description" in sys_cu)
    # 兜底模板：close_up_shot 本身是英文时可直接点名
    en_card = dict(king_card)
    en_card["close_up_shot"] = "a golden crown with three points on the lion's head"
    fb_en = backends.english_delivery_fallback({"card": en_card, "detected": {"target_word": "king"}}, enriched)
    check("兜底模板采用英文 close_up_shot", "CLOSE-UP SHOT of a golden crown" in fb_en)
    check("兜底模板(英文特写)仍为纯英文", not backends.contains_cjk(fb_en))

    print(f"\n结果：{PASS} PASS / {FAIL} FAIL")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
