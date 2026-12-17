# -*- coding: utf-8 -*-
"""意图具象化引擎（核心）。

三条原则（来自可行性分析报告）：
1. 目标不是"更长"，而是"更贴切"——把抽象概念换成受众先备认知里的具体承载。
2. 受众/知识水平是驱动变量——年龄段决定选哪张卡、用多简单的措辞。
3. 零追问 + 不静默失败——缺信息用画像默认补齐，低置信度写进 warnings。

确定性、可测试：具象化本身不调用 LLM（LLM 只在 backends 生成答案时用）。
"""
import re
from . import seed_library


# 意图类型识别
_INTENT_PATTERNS = [
    ("视频", ["视频", "动画", "短片", "拍一段", "video"]),
    ("图片", ["图片", "图", "画一张", "绘本", "图像", "picture"]),
    ("出题", ["出题", "练习题", "小测验", "考一考", "习题"]),
    ("翻译", ["翻译", " translate", "译成"]),
    ("讲解", ["讲解", "解释", "讲讲", "介绍", "什么意思", "教"]),
]

# 模糊指代
_VAGUE = ["这个单词", "这个词", "这个字", "它", "这个东西", "这个", "该词"]

# 非任务输入（闲聊/寒暄）—— 不应被具象化，避免噪音
_NON_TASK = {
    "你好", "您好", "嗨", "hi", "hello", "谢谢", "谢谢你", "感谢", "好的", "好", "明白",
    "收到", "再见", "拜拜", "bye", "早上好", "晚安", "是的", "对", "嗯", "哦", "ok",
}


def parse(question, enriched):
    """解析槽位：目标概念、模糊指代、意图类型、领域。"""
    text = (question or "").strip()
    detected = {
        "original": text,
        "target_word": None,
        "target_text": None,
        "vague_refs": [],
        "intent_type": None,
        "domain_from_text": None,
        "is_task": True,
    }
    warnings = []

    # 非任务输入：短句且命中寒暄词典 → 直接判定，不具象化
    norm = re.sub(r"[\s，。！？,.!?]", "", text).lower()
    if len(norm) <= 8 and any(norm == k or k in norm for k in _NON_TASK):
        detected["is_task"] = False
        return detected, warnings

    # 领域（文本优先，其次画像）
    d_text, _ = seed_library.detect_domain(text)
    detected["domain_from_text"] = d_text

    # 目标词：优先引号内，其次同义词表
    quoted = re.findall(r"[『\"“]([^』\"”]{1,12})[』\"”]", text)
    syn = seed_library.synonym_of(text)
    if quoted:
        detected["target_text"] = quoted[0]
        if syn:
            detected["target_word"] = syn["word"]
    elif syn:
        detected["target_word"] = syn["word"]
        detected["target_text"] = syn["matched_text"]

    # 模糊指代
    detected["vague_refs"] = [v for v in _VAGUE if v in text]

    # 意图类型
    for itype, keys in _INTENT_PATTERNS:
        if any(k in text.lower() for k in keys):
            detected["intent_type"] = itype
            break
    if not detected["intent_type"]:
        detected["intent_type"] = "讲解"

    if not detected["target_word"] and not detected["target_text"]:
        warnings.append("未能从问题中识别明确的目标概念，已保留原句并做通用具体化。")
    return detected, warnings


def _resolve_vague(text, target_word, target_text):
    """模糊指代消解：把『这个单词/它』替换为明确对象。"""
    resolved = text
    label = target_word or target_text
    if not label:
        return resolved, []
    changes = []
    for v in _VAGUE:
        if v in resolved:
            resolved = resolved.replace(v, f"『{label}』")
            changes.append({"from": v, "to": f"『{label}』", "reason": "模糊指代→明确对象", "source": "指代消解"})
    return resolved, changes


def _domain_of(enriched, detected):
    return detected.get("domain_from_text") or enriched.get("domain") or "通用"


def _audience_label(enriched):
    """把"受众"落成具体人物描述，如『6岁的孩子』『6岁的女孩』。

    用户 2026-12-15 反馈：具象化意图里不应写抽象的"受众"，要写成具体的人物。
    """
    aud = (enriched or {}).get("audience") or {}
    age = aud.get("age_years")
    role = aud.get("role") or "孩子"
    gender = aud.get("gender") or ""
    # 身份：优先用画像 role；若是泛称"孩子"且有性别，细化为"男孩/女孩"
    who = role
    if role in ("孩子", "儿童", "受众", "") and gender in ("男", "女"):
        who = "男孩" if gender == "男" else "女孩"
    if age:
        return f"{age}岁的{who}"
    return who or "孩子"



def concretize(question, enriched, card=None, card_source=None):
    """主入口：产出 ConcretizedIntent。

    card: 可选，来自「库内复用 / AI 生成自动采纳 / 用户选定」的讲法卡。
          传入则用该卡具象化；不传则走规则兜底（冷启动生成前的中间态）。
    card_source: 卡片来源标注（library|ai_auto|user_selected），写入 evidence。

    返回 dict：original, detected, concretized, changes, evidence, gen_params, warnings, card
    """
    detected, warnings = parse(question, enriched)
    warnings = list(warnings) + list(enriched.get("warnings") or [])

    original = detected["original"]

    # 闲聊：不具象化
    if not detected["is_task"]:
        return {
            "original": original,
            "detected": detected,
            "concretized": original,  # 原样交回，不添噪音
            "changes": [{"from": original, "to": original, "reason": "非任务输入（寒暄），按设计不具象化", "source": "输入分类"}],
            "evidence": {"matched_card_id": None, "match_reason": "输入分类判定为非任务", "stage": "n/a"},
            "gen_params": {},
            "warnings": warnings,
            "skipped": True,
            "card": None,
        }

    domain = _domain_of(enriched, detected)
    audience_band = (enriched.get("audience") or {}).get("age_band")
    aud_label = _audience_label(enriched)  # 具体人物描述，如"6岁的孩子"
    word = detected.get("target_word") or detected.get("target_text")
    label = word or "这个概念"
    changes = []
    evidence = {"matched_card_id": None, "match_reason": None, "stage": "cold"}
    gen_params = {}
    used_card = None

    if card:
        used_card = card
        evidence = {
            "matched_card_id": card.get("card_id"),
            "match_reason": card.get("match_reason") or f"卡片来源：{card_source or card.get('source', 'unknown')}",
            "prior_knowledge": card.get("prior_knowledge", []),
            "hook_type": card.get("hook_type"),
            "anchor": card.get("anchor"),
            "anchor_reason": card.get("anchor_reason"),
            "confidence": card.get("confidence"),
            "source": card_source or card.get("source"),
            "stage": card.get("stage") or ("warm" if card_source == "library" else "cold"),
        }
        gen_params = dict(card.get("gen_params") or {})
        gen_params["asset_type"] = detected["intent_type"] if detected["intent_type"] in ("视频", "图片") else gen_params.get("asset_type", "视频")

        hook = card.get("hook_one_liner", "")
        sentence = card.get("sentence_pattern", "")
        scene = card.get("story_scene", "")

        # 动作1：抽象→具体（用钩子承载）
        if detected.get("target_text") or word:
            changes.append({
                "from": detected.get("target_text") or word,
                "to": sentence or hook,
                "reason": f"抽象概念→受众先备认知里的具体例子（{card.get('hook_type')}）",
                "source": card.get("card_id", "card"),
            })
        # 动作2：模糊指代消解
        _, vchange = _resolve_vague(original, card.get("word"), detected.get("target_text"))
        changes.extend(vchange)

        # 组装具象化意图（自然语言，交给 AI 的 prompt）
        pieces = []
        head = f"生成一段面向{aud_label}的{domain}内容"
        if detected["intent_type"] in ("视频", "图片"):
            head = f"生成一段面向{aud_label}的{gen_params.get('asset_type', '视频')}"
        pieces.append(head)
        pieces.append(f"帮助{aud_label}理解『{card.get('word_zh') or label}』（{card.get('word')}）")
        anchor = card.get("anchor")
        if anchor:
            pieces.append(f"用{aud_label}熟悉的具体事物『{anchor}』做类比锚点")
        pieces.append(f"用这句具体的话：『{sentence}』")
        pieces.append(f"具象钩子：{hook}")
        close_up = str(card.get("close_up_shot") or "").strip().rstrip("。；; ")
        if scene:
            pieces.append(f"画面：{scene.rstrip('。；; ')}")
        if close_up:
            # 特写镜头由上游 AI 生成卡片时在 close_up_shot 字段里点名给出（拍哪件重点事物、
            # 它的特写长什么样），这里只做组装，不再用"能体现这个概念的标志物"这类笼统措辞。
            pieces.append(f"镜头重点（特写镜头）：{close_up}，把它作为视觉焦点，其余角色与背景作陪衬")
        elif scene:
            # 旧卡/上游漏字段兜底：不静默失败，显式告警，仍保留泛化镜头重点
            warnings.append("卡片缺少『特写镜头』(close_up_shot) 描述，已用泛化镜头重点兜底，无法点名具体标志物。")
            pieces.append("镜头重点：画面要有一个能体现这个概念的标志物的特写镜头，"
                          "让它成为视觉焦点，其余角色与背景作陪衬")
        evidence["close_up_shot"] = close_up or None
        beats = card.get("teaching_beats") or []
        if beats:
            pieces.append(f"讲解节拍：{'；'.join(beats)}")
        concretized = "；".join(pieces) + "。"
    else:
        # 兜底：无卡片 → 规则化具体化，不静默失败
        warnings.append(f"尚无『{label}』的讲法卡，已用通用规则兜底（具体化质量可能较低）。")
        resolved, vchange = _resolve_vague(original, detected.get("target_word"), detected.get("target_text"))
        changes.extend(vchange)
        changes.append({
            "from": label,
            "to": f"一个{aud_label}能观察到的具体例子",
            "reason": "无讲法卡：抽象概念→通用具体化模板",
            "source": "规则兜底",
        })
        gen_params = {"asset_type": detected["intent_type"] if detected["intent_type"] in ("视频", "图片") else "视频", "style": "绘本风", "duration_sec": 12}
        concretized = (
            f"面向{aud_label}，用具体、可观察的例子讲解『{label}』："
            f"先说一个孩子熟悉的事物，再把它和『{label}』联系起来，"
            f"配合简单画面与一句可跟读的短句。原需求：{resolved}"
        )

    return {
        "original": original,
        "detected": detected,
        "concretized": concretized,
        "changes": changes,
        "evidence": evidence,
        "gen_params": gen_params,
        "warnings": warnings,
        "skipped": False,
        "card": used_card,
    }
