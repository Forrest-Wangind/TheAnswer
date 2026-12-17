# -*- coding: utf-8 -*-
"""讲法卡片种子库：加载 + 按 词/领域/年龄段 匹配。

知识源来自 workspace 的《讲法卡片_字段结构与种子库模板.md》。
匹配是可解释的：返回 match_reason，说明为什么选中这张卡。
"""
import json
import os
from pathlib import Path

_DATA = Path(__file__).resolve().parent.parent / "data"
SEED_PATH = _DATA / "seed_cards.json"

# 同义词表：把用户口语中的叫法映射到种子卡的 word
_SYNONYMS = {
    "king": ["国王", "国王的", "king", "皇帝"],
    "queen": ["王后", "女王", "王妃", "queen"],
    "春天": ["春天", "春季", "spring"],
    "比喻": ["比喻", "打比方", "像", "metaphor"],
    "big": ["big", "大", "大小", "大象", "big and small"],
    "等量代换": ["等量代换", "代换", "替换", "等价", "等式"],
}

# 领域关键词，用于从问题文本里辅助判断领域
_DOMAIN_HINTS = {
    "英语": ["英文", "英语", "english", "单词", "word"],
    "语文": ["语文", "中文", "古诗", "句子", "修辞", "比喻"],
    "数学": ["数学", "算式", "等于", "代换", "加减乘除"],
}


def load_cards(path=None):
    p = Path(path) if path else SEED_PATH
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["cards"], data.get("meta", {})


def all_cards():
    return load_cards()[0]


def detect_domain(text):
    """从问题文本推断领域，返回 (domain, hints)。无命中返回 (None, [])。"""
    t = (text or "").lower()
    scores = {}
    for domain, hints in _DOMAIN_HINTS.items():
        s = sum(1 for h in hints if h.lower() in t)
        if s:
            scores[domain] = s
    if not scores:
        return None, []
    best = max(scores, key=scores.get)
    return best, [d for d in scores if d == best]


def _age_band_index(band):
    """年龄段 label → 序号区间，用于判断是否覆盖。"""
    order = ["3-4", "4-5", "5-6", "7-8", "9-10", "11-12", "13-15"]
    m = None
    if band:
        import re
        m = re.search(r"(\d+)\s*-\s*(\d+)", str(band))
    if not m:
        return None
    lo, hi = int(m.group(1)), int(m.group(2))
    return lo, hi


def _band_covered(card_bands, audience_band):
    a = _age_band_index(audience_band)
    if not a or not card_bands:
        return False
    for cb in card_bands:
        c = _age_band_index(cb)
        if not c:
            continue
        # 区间有交集即视为适配
        if max(a[0], c[0]) <= min(a[1], c[1]):
            return True
    return False


def match(word=None, domain=None, age_band=None):
    """按 目标词 + 领域 + 年龄段 匹配最佳讲法卡。

    返回 {"card":..., "score":..., "match_reason":...} 或 None。
    """
    cards, _ = load_cards()
    candidates = []

    for card in cards:
        score = 0
        reasons = []
        # 1) 目标词命中（最强信号）
        if word:
            w = str(word).lower()
            syns = [s.lower() for s in _SYNONYMS.get(card["word"], [])]
            if w == card["word"].lower() or w == card["word_zh"]:
                score += 10
                reasons.append(f"目标词『{word}』与卡片词一致")
            elif any(w == s or (len(w) >= 2 and w in s) for s in syns):
                score += 8
                reasons.append(f"目标词『{word}』命中同义词表")
            elif w in card.get("word", "").lower() or w in card.get("word_zh", ""):
                score += 4
                reasons.append("目标词部分匹配")
        # 2) 领域一致
        if domain and card.get("domain") == domain:
            score += 3
            reasons.append(f"领域『{domain}』一致")
        elif domain and card.get("domain") != domain:
            score -= 2
            reasons.append(f"领域不一致（卡片={card.get('domain')}，问题={domain}）")
        # 3) 年龄段覆盖
        if age_band:
            if _band_covered(card.get("age_band"), age_band):
                score += 2
                reasons.append(f"年龄段『{age_band}』在卡片适用范围")
            else:
                score -= 1
                reasons.append(f"年龄段『{age_band}』不在卡片适用范围")

        if score > 0:
            candidates.append({"card": card, "score": score, "match_reason": "；".join(reasons)})

    if not candidates:
        return None
    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates[0]


def synonym_of(text, word_hint=None):
    """从文本里找出命中的卡片词（返回 dict(word, matched_text)）。"""
    t = (text or "").lower()
    best = None
    for cardword, syns in _SYNONYMS.items():
        for s in syns:
            if s.lower() in t:
                if best is None or len(s) > len(best["matched_text"]):
                    best = {"word": cardword, "matched_text": s}
    return best
