# -*- coding: utf-8 -*-
"""动态讲法卡片库（取代旧的固定种子库）。

设计要点（用户 2026-12-15 新需求）：
- 冷启动阶段卡片库默认为空；卡片由 AI 结合画像+问题生成，用户确认后入库。
- 每张卡片必须「关联」生成它的预设资料（画像）与原始问题，可追溯。
- 卡片带置信度与阶段：confidence=auto 时自动采纳；否则展示前 5 条让用户选。
- 后期卡片库丰富后，先按 word/domain/age_band 检索复用，作为 context 喂给 AI 回答。

本模块只做本地 JSON 持久化与检索（零依赖、原子写入、不静默失败）。
"""
import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from . import seed_library  # 复用领域识别与年龄段工具，不依赖固定卡片内容

_DATA = Path(__file__).resolve().parent.parent / "data"
LIB_PATH = _DATA / "cards.json"

# 一条卡片的最小结构（字段来自《讲法卡片_字段结构与种子库模板.md》，裁剪为具象化所需）
REQUIRED_FIELDS = ("card_id", "word", "word_zh", "domain", "hook_one_liner")


def _ensure():
    LIB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _load():
    if not LIB_PATH.exists():
        return {"meta": {}, "cards": []}
    try:
        with open(LIB_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"meta": {}, "cards": []}


def _write(obj):
    _ensure()
    tmp = LIB_PATH.with_suffix(LIB_PATH.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    tmp.replace(LIB_PATH)


def all_cards():
    return _load()["cards"]


def stats():
    cards = all_cards()
    domains = {}
    for c in cards:
        domains[c.get("domain", "通用")] = domains.get(c.get("domain", "通用"), 0) + 1
    return {"count": len(cards), "domains": domains, "stage": "cold" if len(cards) < 5 else "warm"}


def add_card(card, *, profile=None, question=None, source="ai", confirmed=False, confidence=None):
    """新增一条卡片并关联预设资料与问题；按 (word, domain, hook) 去重。

    source: ai | user_selected | seed
    confirmed: 是否已经用户确认（未确认的 AI 候选不进入主库）
    返回 (card, created_bool)。
    """
    cards = _load()["cards"]
    word = (card.get("word") or card.get("word_zh") or "").strip()
    hook = (card.get("hook_one_liner") or "").strip()
    domain = card.get("domain") or "通用"

    for existing in cards:
        if (existing.get("word") or existing.get("word_zh") or "").strip() == word \
                and (existing.get("hook_one_liner") or "").strip() == hook \
                and existing.get("domain") == domain:
            existing["used_count"] = existing.get("used_count", 0) + 1
            existing["last_used_at"] = datetime.now().isoformat(timespec="seconds")
            _write({"meta": _load().get("meta", {}), "cards": cards})
            return existing, False

    new = dict(card)
    new["card_id"] = card.get("card_id") or f"c{uuid.uuid4().hex[:8]}"
    new["domain"] = domain
    new["confidence"] = confidence
    new["source"] = source
    new["confirmed"] = bool(confirmed)
    new["created_at"] = datetime.now().isoformat(timespec="seconds")
    new["used_count"] = 1
    new["last_used_at"] = new["created_at"]
    # 关联：生成时的预设资料与原始问题（可追溯）
    new["linked_profile"] = {
        "profile_id": (profile or {}).get("profile_id"),
        "audience": (profile or {}).get("audience") or {},
        "speaker": (profile or {}).get("speaker") or {},
        "domain": (profile or {}).get("domain"),
    }
    new["linked_question"] = question or ""
    cards.append(new)
    _write({"meta": _load().get("meta", {}), "cards": cards})
    return new, True


# 详情页允许编辑的字段白名单（元数据如 card_id/source/confirmed/关联信息不可改）
EDITABLE_FIELDS = (
    "word", "word_zh", "domain", "hook_type", "anchor", "anchor_reason",
    "hook_one_liner", "hook_explain", "sentence_pattern", "prior_knowledge",
    "story_scene", "close_up_shot", "teaching_beats", "age_band", "confidence", "gen_params",
)
# 列表型字段：前端可能以换行字符串提交，统一切成 list
_LIST_FIELDS = ("prior_knowledge", "teaching_beats", "age_band")


def _normalize_field(key, value):
    if key in _LIST_FIELDS:
        if isinstance(value, str):
            return [x.strip() for x in re.split(r"[\n,，]", value) if x.strip()]
        if isinstance(value, list):
            return [str(x).strip() for x in value if str(x).strip()]
        return []
    if key == "confidence":
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return None  # 不覆盖
    if key == "gen_params":
        return value if isinstance(value, dict) else {}
    return str(value) if value is not None else ""


def update_card(card_id, fields):
    """编辑一张入库卡的可编辑字段，原子写入。

    返回更新后的 card 或 None（不存在 / card_id 非法 / 无有效字段）。
    只改 EDITABLE_FIELDS 白名单字段；元数据与关联信息保持不变。
    """
    if not isinstance(card_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", card_id):
        return None
    if not isinstance(fields, dict):
        return None
    data = _load()
    target = None
    for c in data["cards"]:
        if c.get("card_id") == card_id:
            target = c
            break
    if target is None:
        return None
    changed = False
    for key in EDITABLE_FIELDS:
        if key not in fields:
            continue
        val = _normalize_field(key, fields[key])
        if val is None:
            continue
        target[key] = val
        changed = True
    if not changed:
        return target
    target["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _write(data)
    return target


def delete_card(card_id):
    """删除一张卡片（原子写入）。

    返回被删除的 card（dict）或 None（不存在 / card_id 非法）。
    card_id 做白名单校验，防止异常 id 影响库文件。
    """
    if not isinstance(card_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", card_id):
        return None
    data = _load()
    kept = []
    removed = None
    for c in data["cards"]:
        if c.get("card_id") == card_id and removed is None:
            removed = dict(c)
        else:
            kept.append(c)
    if removed is None:
        return None
    data["cards"] = kept
    _write(data)
    return removed


def confirm_card(card_id):
    """把某条候选卡标记为已确认（用户从 top5 里选用 / 库内复用）。"""
    data = _load()
    for c in data["cards"]:
        if c.get("card_id") == card_id:
            c["confirmed"] = True
            c["confirmed_at"] = datetime.now().isoformat(timespec="seconds")
            _write(data)
            return c
    return None


def mark_used(card_id):
    """记录一次复用，累加 used_count 并更新时间。"""
    data = _load()
    for c in data["cards"]:
        if c.get("card_id") == card_id:
            c["used_count"] = c.get("used_count", 0) + 1
            c["last_used_at"] = datetime.now().isoformat(timespec="seconds")
            _write(data)
            return c
    return None


def match_candidates(word=None, domain=None, age_band=None, limit=5):
    """从动态库检索相关卡（复用 seed_library 的打分逻辑，但作用于动态库）。

    返回按分排序的 [{card, score, match_reason}]，只返回已确认的卡片用于回答。
    """
    cards = [c for c in all_cards() if c.get("confirmed")]
    # 用临时文件让 seed_library 的匹配逻辑作用于动态库
    scored = []
    for c in cards:
        score = 0
        reasons = []
        if word:
            w = str(word).lower()
            if w == str(c.get("word", "")).lower() or w == str(c.get("word_zh", "")).strip():
                score += 10
                reasons.append(f"目标词『{word}』一致")
            elif w and (w in str(c.get("word", "")).lower() or w in str(c.get("word_zh", ""))):
                score += 4
                reasons.append("目标词部分匹配")
        if domain and c.get("domain") == domain:
            score += 3
            reasons.append(f"领域『{domain}』一致")
        elif domain and c.get("domain") not in (None, domain, "通用"):
            score -= 2
            reasons.append("领域不一致")
        if age_band and c.get("age_band"):
            if seed_library._band_covered(c.get("age_band"), age_band):
                score += 2
                reasons.append(f"年龄段『{age_band}』适配")
            else:
                score -= 1
        if score > 0:
            scored.append({"card": c, "score": score, "match_reason": "；".join(reasons)})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


def pick_best(word=None, domain=None, age_band=None, min_score=8):
    """成熟期检索：返回 (best_card, evidence) 或 (None, None)。min_score 防止弱匹配污染。"""
    cands = match_candidates(word=word, domain=domain, age_band=age_band)
    if not cands or cands[0]["score"] < min_score:
        return None, None
    top = cands[0]
    evidence = {
        "matched_card_id": top["card"].get("card_id"),
        "match_reason": "库内复用：" + top["match_reason"],
        "hook_type": top["card"].get("hook_type"),
        "prior_knowledge": top["card"].get("prior_knowledge", []),
        "source": top["card"].get("source"),
        "stage": "warm",
    }
    return top["card"], evidence


def brief(card):
    """卡片摘要（给前端展示候选卡用）。"""
    return {
        "card_id": card.get("card_id"),
        "word": card.get("word"),
        "word_zh": card.get("word_zh"),
        "domain": card.get("domain"),
        "hook_type": card.get("hook_type"),
        "anchor": card.get("anchor", ""),
        "anchor_reason": card.get("anchor_reason", ""),
        "hook_one_liner": card.get("hook_one_liner"),
        "sentence_pattern": card.get("sentence_pattern", ""),
        "story_scene": card.get("story_scene", ""),
        "close_up_shot": card.get("close_up_shot", ""),
        "age_band": card.get("age_band", []),
        "confidence": card.get("confidence"),
    }
