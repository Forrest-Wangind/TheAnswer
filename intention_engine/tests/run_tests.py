# -*- coding: utf-8 -*-
"""测试运行器：验证动态讲法卡架构（冷启动分流/关联入库/库内复用/具象化/兜底）。

- 生成环节用确定性 MockCardGenerator，不消耗 token、不依赖网络与真实卡片库。
- 卡片库用隔离临时文件，绝不污染 data/cards.json。
- 可直接运行： python3 tests/run_tests.py
- 也可被服务端 /api/run-tests 调用：run_all() -> (summary, cases, full_result)
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import profiles, engine, backends, card_store, card_generator  # noqa: E402

TEST_SET = Path(__file__).resolve().parent / "test_set.json"
RESULT_PATH = Path(__file__).resolve().parent / "results" / "result_latest.json"
ISOLATED_LIB = Path(__file__).resolve().parent / "results" / "_isolated_cards.json"

# flow 中文说明：让 F01_cold_select 这类 ID 对阅读者一眼可懂
FLOW_DESC = {
    "parse": "输入分类：闲聊寒暄不进入具象化，避免噪音",
    "select": "冷启动分流：置信度低时返回 Top5 候选卡供用户选",
    "auto": "冷启动分流：置信度高时自动采纳讲法卡",
    "concretize": "具象化质量：用指定卡把抽象概念转成具体表达",
    "confirm": "关联入库：用户选卡后，卡片关联画像与原始问题",
    "reuse": "库内复用：按目标词/领域/年龄段命中已有卡",
    "fallback": "规则兜底：库内无卡时用通用模板具体化，不静默失败",
    "prompt": "Prompt 原则：以受众孩子为中心，不泄露使用者信息",
    "anchor": "知识水平锚点：先评估熟悉事物再挑通用锚点，性别仅软参考",
    "copyright": "版权规避：禁具体 IP、兜底净化、受众写成具体人物",
    "lang": "答案讲解语言：全英语仅对英语类问题生效，其他学科自动回落中英结合",
    "delivery": "全英文交付提示词：仅英语类问题生成，带语言锁、零汉字兜底；非英语学科不生成",
}

# 用例 ID 前缀含义
ID_PREFIX_DESC = {
    "F": "F = Flow 基准用例（覆盖 10 种流程）",
    "E": "E = 扩展用例（多学科 / 多年龄段 / 多性别 / 多知识点）",
    "S": "S = 场景化英语用例（不同年级的交际用语与场景）",
    "L": "L = 答案讲解语言模式用例（全英语 / 中英结合）",
    "D": "D = 全英文交付提示词用例（外传给下游 AI 的提示词强制纯英文）",
}

# 会走「具象化问答」路径的 flow（用于统计讲法卡命中率的分母）
CONCRETIZE_FLOWS = {"auto", "concretize", "confirm", "reuse", "fallback"}


def _reset_lib():
    card_store._write({"meta": {"isolated": True}, "cards": []})


def _assert(assertions, name, expect, actual, ok):
    """记录一条可解释的断言：期望值、实际值、是否通过。不改变 PASS/FAIL 判定。"""
    assertions.append({
        "name": name,
        "expect": expect,
        "actual": actual,
        "pass": bool(ok),
    })
    return bool(ok)


def _run_case(tc):
    """按 flow 执行单个用例，返回 (record, pass_bool, failures)。"""
    flow = tc["flow"]
    expect = tc.get("expect", {})
    profile = tc["profile"]
    question = tc["question"]
    enriched = profiles.enrich(profile)
    detected, _ = engine.parse(question, enriched)
    mock = backends.MockLLMBackend()
    failures = []
    assertions = []
    record = {
        "id": tc["id"], "group": tc["group"], "flow": flow,
        "flow_desc": FLOW_DESC.get(flow, flow),
        "id_desc": ID_PREFIX_DESC.get((tc["id"] or "?")[0], "用例"),
        "question": question, "domain": enriched.get("domain"),
        "audience_age_band": (enriched.get("audience") or {}).get("age_band"),
        "audience_gender": (enriched.get("audience") or {}).get("gender") or "未指定",
        "audience_stage": (enriched.get("audience") or {}).get("stage"),
        "subject": tc.get("subject"),
        "scene_category": (tc.get("group", "").split("·")[1].split("（")[0]
                           if "·" in tc.get("group", "") else None),
        "detected": detected,
    }

    if flow == "parse":
        if detected.get("is_task") is not False:
            failures.append("应判定为非任务输入")
        _assert(assertions, "判定为非任务输入", False, detected.get("is_task"),
                detected.get("is_task") is False)
        intent = engine.concretize(question, enriched)
        if not intent.get("skipped"):
            failures.append("非任务输入应 skipped")
        _assert(assertions, "非任务输入被跳过", True, intent.get("skipped"),
                bool(intent.get("skipped")))
        record.update({"skipped": intent.get("skipped"), "route": "skip"})
        if expect.get("skipped") and not intent.get("skipped"):
            failures.append("期望 skipped=True")

    if flow == "prompt":
        # 回归测试：卡片生成 prompt 必须以受众孩子为中心，不得泄露使用者（长辈）信息
        msgs = card_generator.build_messages(enriched, question, detected=detected)
        system = msgs[0]["content"]
        user = " ".join(m["content"] for m in msgs if m["role"] == "user")
        speaker_role = (profile.get("speaker") or {}).get("role", "")
        has_speaker = bool(speaker_role and speaker_role in user)
        ban_elder = "严格禁止" in system and "爷爷" in system
        has_audience = "受众（孩子）画像" in user or "孩子画像" in user
        record.update({
            "route": "prompt", "speaker_role": speaker_role,
            "speaker_in_user": has_speaker, "ban_elder_analogy": ban_elder,
            "audience_in_user": has_audience,
        })
        if expect.get("no_speaker_in_user"):
            _assert(assertions, "prompt 不含使用者信息", "不含", "含" if has_speaker else "不含", not has_speaker)
            if has_speaker:
                failures.append(f"user prompt 不应包含使用者『{speaker_role}』信息")
        if expect.get("ban_elder_analogy"):
            _assert(assertions, "prompt 禁止长辈类比", True, ban_elder, ban_elder)
            if not ban_elder:
                failures.append("system 未禁止长辈口吻类比")
        if expect.get("audience_in_user"):
            _assert(assertions, "prompt 含受众孩子画像", True, has_audience, has_audience)
            if not has_audience:
                failures.append("user prompt 应包含孩子画像")

    if flow == "anchor":
        # 回归测试：先按知识水平评估具体熟悉事物，再挑具体锚点；性别仅软参考；禁止空泛人物形象
        msgs = card_generator.build_messages(enriched, question, detected=detected)
        system = msgs[0]["content"]
        user = " ".join(m["content"] for m in msgs if m["role"] == "user")
        gender = (profile.get("audience") or {}).get("gender", "")
        flags = {
            "knowledge_assessment_step": ("第一步" in system and "知识水平评估" in system),
            "ban_vague_persona": ("空泛人物形象" in system and "小人儿" in system),
            "gender_hint_in_system": bool(gender and "兴趣倾向" in system),
            "gender_in_user": bool(gender and gender in user),
            "speaker_in_user": bool((profile.get("speaker") or {}).get("role", "") in user
                                    and (profile.get("speaker") or {}).get("role")),
            "concrete_example_in_system": ("草原上的狮子" in system and "去动物园看狮子" in system),
            "no_ip_example_in_system": ("版权红线" in system and "木法沙" in system and "狮子王" in system),
        }
        record.update({"route": "anchor", "gender": gender, "flags": flags})
        checks = {
            "has_knowledge_assessment_step": "knowledge_assessment_step",
            "ban_vague_persona": "ban_vague_persona",
            "gender_hint_in_system": "gender_hint_in_system",
            "gender_in_user": "gender_in_user",
            "concrete_example_in_system": "concrete_example_in_system",
            "no_ip_example_in_system": "no_ip_example_in_system",
        }
        ANCHOR_LABEL = {
            "has_knowledge_assessment_step": "prompt 含知识水平评估步骤",
            "ban_vague_persona": "prompt 禁空泛人物形象",
            "gender_hint_in_system": "prompt 含性别软倾向提示",
            "gender_in_user": "prompt 含受众性别",
            "concrete_example_in_system": "prompt 含具体事物示例",
            "no_ip_example_in_system": "prompt 含版权红线禁 IP",
        }
        for exp_key, flag_key in checks.items():
            if expect.get(exp_key):
                _assert(assertions, ANCHOR_LABEL.get(exp_key, exp_key), True,
                        flags[flag_key], flags[flag_key])
                if not flags[flag_key]:
                    failures.append(f"prompt 缺少『{exp_key}』")
        if expect.get("no_speaker_in_user"):
            _assert(assertions, "prompt 不含使用者信息", "不含",
                    "含" if flags["speaker_in_user"] else "不含", not flags["speaker_in_user"])
            if flags["speaker_in_user"]:
                failures.append("user prompt 不应包含使用者信息")

    if flow == "copyright":
        # 回归测试：prompt 禁具体 IP；净化函数替换 IP；受众写成具体人物而非抽象"受众"
        msgs = card_generator.build_messages(enriched, question, detected=detected)
        system = msgs[0]["content"]
        ip_banned = ("版权红线" in system and "木法沙" in system and "蜘蛛侠" in system)
        cleaned, hits = card_generator.sanitize_ip("《狮子王》里的木法沙（Mufasa）和艾莎")
        sanitize_ok = ("木法沙" not in cleaned and "艾莎" not in cleaned and len(hits) >= 2)
        aud_label = engine._audience_label(enriched)
        card = {
            "card_id": "c_copy", "word": "king", "word_zh": "国王",
            "anchor": "草原上的狮子", "hook_one_liner": "狮子是草原之王",
            "sentence_pattern": "The lion is the king.", "story_scene": "草原上的狮子",
            "teaching_beats": [], "confidence": 0.9, "gen_params": {},
        }
        intent = engine.concretize(question, enriched, card=card, card_source="ai_auto")
        concretized = intent["concretized"]
        audience_specific = ("6岁" in aud_label and aud_label in concretized)
        no_vague_audience = ("受众" not in concretized)
        flags = {
            "ip_banned_in_prompt": ip_banned, "sanitize_removes_ip": sanitize_ok,
            "audience_specific": audience_specific, "no_vague_audience": no_vague_audience,
        }
        record.update({"route": "copyright", "audience_label": aud_label,
                       "sanitized": cleaned, "concretized": concretized, "flags": flags})
        checks = {
            "ban_ip_in_prompt": "ip_banned_in_prompt",
            "sanitize_removes_ip": "sanitize_removes_ip",
            "audience_specific": "audience_specific",
            "no_vague_audience": "no_vague_audience",
        }
        COPY_LABEL = {
            "ban_ip_in_prompt": "prompt 禁用具体 IP",
            "sanitize_removes_ip": "IP 净化生效",
            "audience_specific": "受众写成具体人物",
            "no_vague_audience": "无抽象『受众』表述",
        }
        for exp_key, flag_key in checks.items():
            if expect.get(exp_key):
                _assert(assertions, COPY_LABEL.get(exp_key, exp_key), True,
                        flags[flag_key], flags[flag_key])
                if not flags[flag_key]:
                    failures.append(f"版权/受众断言未通过：{exp_key}")

    if flow == "lang":
        # 回归测试：学科门控 → 生效语言 → prompt 严格分流
        # 画像设置只是"意图"，真正生效语言由问题学科决定：全英语仅对英语类问题生效。
        lang_cfg = profiles.normalize_answer_language(enriched.get("answer_language"))
        gate = profiles.effective_answer_language(enriched, question, detected)
        lang = gate["language"]
        runtime_enriched = {**enriched, "answer_language": lang}
        msgs = backends.build_answer_messages({"concretized": "测试具象化意图", "changes": []},
                                              question=question, enriched=runtime_enriched)
        system = msgs[0]["content"]
        user = msgs[1]["content"]
        has_en_rule = "【讲解语言·全英语】" in system
        has_bi_rule = "【讲解语言·中英结合】" in system
        user_has_lang = "讲解语言模式" in user
        flags = {
            "configured_language": lang_cfg, "answer_language": lang,
            "english_applied": gate["english_applied"], "downgraded": gate["downgraded"],
            "problem_domain": gate["domain"], "reason": gate["reason"],
            "has_en_rule": has_en_rule, "has_bi_rule": has_bi_rule,
            "user_has_lang": user_has_lang,
            "system_snippet": system[-160:],
        }
        record.update({"route": "lang", "flags": flags, "answer_language": lang,
                       "language_decision": gate})
        want = expect.get("answer_language") or "bilingual"
        ok_eff = lang == want
        _assert(assertions, "门控后生效语言", want, lang, ok_eff)
        if not ok_eff:
            failures.append(f"生效语言应为 {want}，实际 {lang}")
        if expect.get("downgraded") is not None:
            ok_dg = gate["downgraded"] == expect["downgraded"]
            _assert(assertions, "学科门控是否回落", expect["downgraded"], gate["downgraded"], ok_dg)
            if not ok_dg:
                failures.append(f"门控回落应为 {expect['downgraded']}，实际 {gate['downgraded']}")
        if expect.get("problem_domain"):
            ok_dom = gate["domain"] == expect["problem_domain"]
            _assert(assertions, "判定学科", expect["problem_domain"], gate["domain"], ok_dom)
            if not ok_dom:
                failures.append(f"判定学科应为 {expect['problem_domain']}，实际 {gate['domain']}")
        if want == "english":
            ok_rule = has_en_rule and not has_bi_rule
            _assert(assertions, "全英语模式 prompt 命中全英语规则", "全英语规则", "是" if ok_rule else "否", ok_rule)
            if not ok_rule:
                failures.append("english 生效时应只命中全英语规则，不应命中中英结合规则")
        else:
            ok_rule = has_bi_rule and not has_en_rule
            _assert(assertions, "中英结合模式 prompt 命中中英规则", "中英结合规则", "是" if ok_rule else "否", ok_rule)
            if not ok_rule:
                failures.append("bilingual 生效时应只命中中英结合规则，不应命中全英语规则")
        _assert(assertions, "user prompt 标明讲解语言模式", True, user_has_lang, user_has_lang)
        if not user_has_lang:
            failures.append("user prompt 应包含讲解语言模式说明")

    if flow == "delivery":
        # 全英文交付提示词（离线确定性）：仅英语类问题生成；外传下游 AI 的提示词须强制英文且兜底零中文。
        # 非英语学科即便画像设 english，也经门控回落到 bilingual，不应生成英文交付提示词。
        card = {
            "word": "lever", "word_zh": "杠杆",
            "sentence_pattern": "A seesaw is a lever.",
            "anchor": "公园里的跷跷板",
            "hook_one_liner": "跷跷板就是一根会翘起来的棍子。",
            "story_scene": "公园里，一个男孩坐在跷跷板一头。",
            "teaching_beats": ["先问跷跷板为什么会一上一下", "指出中间的小墩子叫支点"],
        }
        fake_intent = {
            "concretized": "生成一段面向5岁孩子的英语内容；帮助理解『杠杆』（lever）；用跷跷板做类比锚点。",
            "card": card, "detected": {"target_word": "lever"},
        }
        gate = profiles.effective_answer_language(enriched, question, detected)
        should_generate = gate["language"] == "english"
        record.update({"route": "delivery", "language_decision": gate,
                       "english_delivery": should_generate, "reason": gate["reason"]})
        _assert(assertions, "是否生成英文交付提示词", bool(expect.get("english_delivery")),
                should_generate, should_generate == bool(expect.get("english_delivery")))
        if should_generate != bool(expect.get("english_delivery")):
            failures.append(f"英文交付提示词生成判定应为 {expect.get('english_delivery')}，实际 {should_generate}（{gate['reason']}）")

        msgs = backends.build_delivery_messages(fake_intent, question=question, enriched=enriched)
        system = msgs[0]["content"]
        user = msgs[1]["content"]
        has_lang_lock = ("English ONLY" in system and "Chinese" in system and "INVALID" in system)
        has_structure = all(k in system for k in ("Narration script", "On-screen captions", "Key sentence"))
        has_brief = "Teaching brief" in user and "zero chinese" in user.lower()
        fb_text = backends.english_delivery_fallback(fake_intent, enriched)
        fb_clean = not backends.contains_cjk(fb_text)
        fb_rule = "English only" in fb_text and "lever" in fb_text
        cjk_detect = backends.contains_cjk("跷跷板") and not backends.contains_cjk("A seesaw is a lever.")
        flags = {
            "has_lang_lock": has_lang_lock, "has_structure": has_structure,
            "has_brief": has_brief, "fallback_clean": fb_clean, "fallback_rule": fb_rule,
            "cjk_detect": cjk_detect,
        }
        record.update({"flags": flags, "fallback_prompt": fb_text})
        # 结构/兜底能力本身就地校验（函数能力回归），与是否生成无关
        for name, ok in [
            ("delivery prompt 含英文语言锁与禁止中文条款", has_lang_lock),
            ("delivery prompt 含旁白/字幕/关键句结构要求", has_structure),
            ("delivery user prompt 携带原始简报并要求零中文", has_brief),
            ("确定性英文兜底模板零汉字", fb_clean),
            ("兜底模板保留目标词与英文规则", fb_rule),
            ("汉字检测能识别中文且不误伤英文", cjk_detect),
        ]:
            _assert(assertions, name, True, ok, ok)
            if not ok:
                failures.append(name + " 未通过")

    if flow in ("select", "auto"):
        _reset_lib()
        gen = card_generator.MockCardGenerator(high_confidence=bool(tc.get("mock_high_confidence")))
        r = gen.generate(enriched, question, detected=detected)
        decision = r["decision"]
        record.update({
            "route": decision["mode"], "mode": decision["mode"],
            "candidate_count": len(decision["candidates"]),
            "confidence_max": max([c["confidence"] for c in r["cards"]], default=None),
            "candidates": [card_store.brief(c) for c in r["cards"]],
            "need_selection": decision["mode"] == "select",
        })
        if expect.get("route"):
            ok = decision["mode"] == expect["route"]
            _assert(assertions, "分流路由", expect["route"], decision["mode"], ok)
            if not ok:
                failures.append(f"route 应为 {expect['route']}，实际 {decision['mode']}")
        if expect.get("candidate_count"):
            ok = len(decision["candidates"]) == expect["candidate_count"]
            _assert(assertions, "候选卡数量", expect["candidate_count"],
                    len(decision["candidates"]), ok)
            if not ok:
                failures.append(f"候选数应为 {expect['candidate_count']}，实际 {len(decision['candidates'])}")
        if expect.get("confidence_min"):
            ok = record["confidence_max"] >= expect["confidence_min"]
            _assert(assertions, "最高置信度 ≥ 门槛", f"≥{expect['confidence_min']}",
                    record["confidence_max"], ok)
            if not ok:
                failures.append(f"最高置信度应 ≥ {expect['confidence_min']}")

    elif flow == "concretize":
        card = dict(tc["card"])
        card["stage"] = "cold"
        intent = engine.concretize(question, enriched, card=card, card_source="user_selected")
        answer = mock.generate(intent, question=question, enriched=enriched)
        record.update({
            "route": "concretize", "concretized": intent["concretized"],
            "changes": intent["changes"], "evidence": intent["evidence"],
            "answer": answer, "skipped": intent["skipped"],
        })
        det = intent["detected"]
        if expect.get("target_word"):
            ok = det.get("target_word") == expect["target_word"]
            _assert(assertions, "目标词识别", expect["target_word"], det.get("target_word"), ok)
            if not ok:
                failures.append(f"目标词应为 {expect['target_word']}，实际 {det.get('target_word')}")
        for s in expect.get("must_contain", []):
            ok = s in intent["concretized"]
            _assert(assertions, f"具象化含『{s}』", "包含", "包含" if ok else "缺失", ok)
            if not ok:
                failures.append(f"具象化文本缺少『{s}』")
        for v in expect.get("must_change_vague", []):
            ok = any(v == c.get("from") for c in intent["changes"])
            _assert(assertions, f"消解模糊指代『{v}』", True, ok, ok)
            if not ok:
                failures.append(f"未消解模糊指代『{v}』")

    elif flow == "confirm":
        _reset_lib()
        gen = card_generator.MockCardGenerator(high_confidence=False)
        r = gen.generate(enriched, question, detected=detected)
        card = r["decision"]["candidates"][0]
        saved, created = card_store.add_card(
            card, profile=profile, question=question,
            source="user_selected", confirmed=True, confidence=card["confidence"],
        )
        intent = engine.concretize(question, enriched, card=saved, card_source="user_selected")
        answer = mock.generate(intent, question=question, enriched=enriched)
        record.update({
            "route": "user_selected", "created": created, "concretized": intent["concretized"],
            "linked_question": saved.get("linked_question"), "linked_profile": saved.get("linked_profile"),
            "confirmed": saved.get("confirmed"), "source": saved.get("source"), "answer": answer,
            "evidence": intent["evidence"],
        })
        if expect.get("linked_question"):
            ok = bool(saved.get("linked_question"))
            _assert(assertions, "卡片关联原始问题", "已关联", "已关联" if ok else "未关联", ok)
            if not ok:
                failures.append("卡片未关联原始问题")
        if expect.get("linked_profile"):
            ok = bool(saved.get("linked_profile", {}).get("audience"))
            _assert(assertions, "卡片关联预设画像", "已关联", "已关联" if ok else "未关联", ok)
            if not ok:
                failures.append("卡片未关联预设画像")
        if expect.get("confirmed"):
            ok = bool(saved.get("confirmed"))
            _assert(assertions, "卡片标记已确认", True, ok, ok)
            if not ok:
                failures.append("卡片未标记已确认")
        if expect.get("source"):
            ok = saved.get("source") == expect["source"]
            _assert(assertions, "卡片来源标注", expect["source"], saved.get("source"), ok)
            if not ok:
                failures.append(f"来源应为 {expect['source']}，实际 {saved.get('source')}")

    elif flow == "reuse":
        _reset_lib()
        seed = dict(tc["seed_card"])
        card_store.add_card(seed, profile=profile, question=question, source="ai", confirmed=True, confidence=seed.get("confidence"))
        best, evidence = card_store.pick_best(
            word=detected.get("target_word") or detected.get("target_text"),
            domain=enriched.get("domain"), age_band=(enriched.get("audience") or {}).get("age_band"),
        )
        route = "library" if best else "fallback"
        intent = engine.concretize(question, enriched, card=best, card_source="library") if best else engine.concretize(question, enriched)
        record.update({
            "route": route, "matched_card_id": (evidence or {}).get("matched_card_id"),
            "match_reason": (evidence or {}).get("match_reason"), "concretized": intent["concretized"],
            "evidence": intent["evidence"],
        })
        if expect.get("route"):
            ok = route == expect["route"]
            _assert(assertions, "检索路由", expect["route"], route, ok)
            if not ok:
                failures.append(f"route 应为 {expect['route']}，实际 {route}")
        if expect.get("matched_card_id"):
            ok = record["matched_card_id"] == expect["matched_card_id"]
            _assert(assertions, "命中目标卡片", expect["matched_card_id"],
                    record["matched_card_id"], ok)
            if not ok:
                failures.append(f"应复用 {expect['matched_card_id']}，实际 {record['matched_card_id']}")

    elif flow == "fallback":
        _reset_lib()
        intent = engine.concretize(question, enriched)  # 库空 → 无卡 → 规则兜底
        answer = mock.generate(intent, question=question, enriched=enriched)
        record.update({
            "route": "fallback", "concretized": intent["concretized"],
            "warnings": intent["warnings"], "skipped": intent["skipped"], "answer": answer,
        })
        if expect.get("expect_warning"):
            ok = bool(intent["warnings"])
            _assert(assertions, "兜底显式告警", "有告警",
                    f"{len(intent['warnings'])} 条告警" if ok else "无告警", ok)
            if not ok:
                failures.append("兜底应有 warnings")
        if expect.get("has_concretized"):
            ok = bool(intent["concretized"])
            _assert(assertions, "兜底仍产出具象化文本", "有文本",
                    "有文本" if ok else "无文本", ok)
            if not ok:
                failures.append("兜底应产出具象化文本")

    # 通用画像维度断言（对所有 flow 生效）：年龄段 / 性别 / 学段
    if expect.get("expect_age_band"):
        ok = record.get("audience_age_band") == expect["expect_age_band"]
        _assert(assertions, "受众年龄段", expect["expect_age_band"],
                record.get("audience_age_band"), ok)
        if not ok:
            failures.append(f"受众年龄段应为 {expect['expect_age_band']}，实际 {record.get('audience_age_band')}")
    if expect.get("expect_gender"):
        actual = (enriched.get("audience") or {}).get("gender")
        ok = actual == expect["expect_gender"]
        _assert(assertions, "受众性别", expect["expect_gender"], actual, ok)
        if not ok:
            failures.append(f"受众性别应为 {expect['expect_gender']}，实际 {actual}")
    if expect.get("expect_stage"):
        actual = (enriched.get("audience") or {}).get("stage")
        ok = actual == expect["expect_stage"]
        _assert(assertions, "受众学段", expect["expect_stage"], actual, ok)
        if not ok:
            failures.append(f"受众学段应为 {expect['expect_stage']}，实际 {actual}")

    # 是否用上讲法卡（用于命中率统计）
    evidence = record.get("evidence") or {}
    used_card = bool(evidence.get("matched_card_id")) or (record.get("route") in ("auto", "user_selected", "concretize", "library"))

    record["assertions"] = assertions
    record["assert_count"] = len(assertions)
    record["used_card"] = used_card
    record["pass"] = len(failures) == 0
    record["failures"] = failures
    return record, record["pass"], failures


def run_all():
    with open(TEST_SET, "r", encoding="utf-8") as f:
        testset = json.load(f)

    # 隔离卡片库：临时文件，测完恢复真实库路径
    real_lib = card_store.LIB_PATH
    card_store.LIB_PATH = ISOLATED_LIB
    ISOLATED_LIB.parent.mkdir(parents=True, exist_ok=True)

    cases = []
    try:
        for tc in testset["cases"]:
            _reset_lib()
            record, passed, _ = _run_case(tc)
            cases.append(record)
    finally:
        card_store.LIB_PATH = real_lib
        try:
            ISOLATED_LIB.unlink()
        except Exception:
            pass

    total = len(cases)
    passed_n = sum(1 for c in cases if c["pass"])

    # 讲法卡命中率：口径明确写进结果集，避免"undefined"与歧义
    # 分母 = 走具象化问答路径的用例（auto/concretize/confirm/reuse/fallback）
    # 分子 = 其中真正用上讲法卡的用例（used_card=True）
    card_flow_cases = [c for c in cases if c["flow"] in CONCRETIZE_FLOWS]
    card_hit_n = sum(1 for c in card_flow_cases if c.get("used_card"))
    card_rate = round(100.0 * card_hit_n / len(card_flow_cases), 1) if card_flow_cases else 0.0

    flows = {}
    subjects = {}
    age_bands = {}
    genders = {}
    scenes = {}
    for c in cases:
        flows[c["flow"]] = flows.get(c["flow"], 0) + 1
        if c.get("subject"):
            subjects[c["subject"]] = subjects.get(c["subject"], 0) + 1
        if c.get("audience_age_band"):
            age_bands[c["audience_age_band"]] = age_bands.get(c["audience_age_band"], 0) + 1
        if c.get("audience_gender"):
            genders[c["audience_gender"]] = genders.get(c["audience_gender"], 0) + 1
        if c.get("scene_category"):
            scenes[c["scene_category"]] = scenes.get(c["scene_category"], 0) + 1
    summary = {
        "total": total,
        "passed": passed_n,
        "failed": total - passed_n,
        "flow_coverage": flows,
        "subject_coverage": subjects,
        "age_band_coverage": dict(sorted(age_bands.items())),
        "gender_coverage": genders,
        "scene_category_coverage": dict(sorted(scenes.items(), key=lambda x: -x[1])),
        # 讲法卡命中率（口径见 card_match_def）
        "card_match_rate": f"{card_rate}%",
        "card_match_def": (
            "分子=具象化时用上讲法卡的用例数（auto/concretize/confirm/reuse 中关联到卡，或库内复用命中）；"
            "分母=走具象化问答路径的用例数（auto/concretize/confirm/reuse/fallback）。"
            "fallback 表示库内无卡、按规则兜底，不计为命中。"
        ),
        "card_match_detail": {
            "hit": card_hit_n,
            "denominator": len(card_flow_cases),
            "fallback": sum(1 for c in card_flow_cases if c["flow"] == "fallback"),
        },
        "id_prefix_def": ID_PREFIX_DESC,
        "flow_desc": FLOW_DESC,
        "pass_def": "每条用例声明若干断言（期望 vs 实际），全部成立即 PASS；任一断言不成立即 FAIL。断言逐条见 cases[].assertions。生成/答案用确定性 Mock，不消耗 token。",
        "backend": "mock（生成/答案均离线确定性；测试目标是卡片架构逻辑，不依赖 DeepSeek token）",
        "run_at": datetime.now().isoformat(timespec="seconds"),
    }
    full = {"meta": testset.get("meta", {}), "summary": summary, "cases": cases}
    return summary, cases, full


def main():
    summary, cases, full = run_all()
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULT_PATH, "w", encoding="utf-8") as f:
        json.dump(full, f, ensure_ascii=False, indent=2)
    print(f"[run_tests] 结果集已写入: {RESULT_PATH}")
    print(f"[run_tests] 汇总: {summary}")
    for c in cases:
        flag = "PASS" if c["pass"] else "FAIL"
        print(f"  [{flag}] {c['id']} | flow={c['flow']} | route={c.get('route')} | {'; '.join(c['failures']) if c['failures'] else 'OK'}")


if __name__ == "__main__":
    main()
