# -*- coding: utf-8 -*-
"""三条非 LLM 策略：S0 只给答案 / S1 直接按题面配配方 / S2 先诊断错因再配配方。

S2 的关键设计：**配方的检索键不是题目，是错因**。
同一道题，孩子错成 queen（混词）和错成空白（不认识），要给的讲法完全不同。
这就是"匹配配方而不是答案"的实际含义。
"""
from data import CAUSES

# ---------- 通用语言知识（刻意写死在规则里，用来量化"规则要多少先验知识"） ----------
NEIGHBOR = {
    "king": {"queen", "prince", "princess"},
    "mother": {"father", "sister", "brother"},
    "father": {"mother"},
    "nose": {"mouth", "ear", "eye", "eyes"},
    "mouth": {"nose", "ear",
              "eye"},
    "banana": {"apple", "orange", "pear"},
    "apple": {"banana", "pear", "orange"},
    "in": {"on", "under", "at"},
    "on": {"in", "under"},
    "What": {"Who", "Where", "When", "How"},
    "Who": {"What", "Where"},
}
INFLECT = {
    "eyes": {"eye"}, "eye": {"eyes"},
    "have": {"has", "had"}, "has": {"have"},
    "an": {"a"}, "a": {"an"},
    "is": {"are", "am"},
}
# 错因 → 讲法类型（这张表就是产品里最该沉淀的"教学法知识"）
CAUSE_TO_HOOK = {
    "word_confusion": "contrast",
    "vocab_unknown": "analogy",
    "grammar_form": "chant",
    "spelling_phonics": "phonics",
    "comprehension": "scene",
    "careless": "check",
}


def lev(a, b):
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def is_cjk_char(s):
    return len(s) == 1 and "\u4e00" <= s <= "\u9fff"


# ---------- 诊断 ----------
def diagnose_rule(item, child):
    """只用通用规则 + 通用语言知识，不看本题真值。"""
    raw = (item["raw"] or "").strip()
    key = item["key"]

    if not raw:
        return "vocab_unknown", key, "没有作答"
    if raw == key:
        return "careless", key, "答对了但被判错"
    # 单个汉字：编辑距离无意义，几乎都是字形/同音混
    if is_cjk_char(raw) and is_cjk_char(key):
        return "word_confusion", f"{key}/{raw}", "单字互混"
    # 顺序铁律：先形态，再语义邻近，最后才是"拼写距离"。
    # 反过来（先算编辑距离）会把 eyes/eye、have/has 判成拼写错，
    # 把 mother/father、What/Who 判成拼写错 —— 这是规则版最容易犯的错。
    if raw in INFLECT.get(key, set()) or key in INFLECT.get(raw, set()):
        return "grammar_form", key, "形态变体"
    if raw in NEIGHBOR.get(key, set()):
        return "word_confusion", f"{key}/{raw}", "语义邻域"
    if lev(raw, key) <= 2 and len(key) >= 3:
        return "spelling_phonics", key, f"编辑距离 {lev(raw, key)}"
    # 目标词不在已知词表 → 不认识
    if key not in child["known"]:
        return "vocab_unknown", key, "目标词不在已知词表"
    return "comprehension", key, "其余归为审题"


# ---------- 配方检索 ----------
def select_recipe(item, child, cause):
    cands = [r for r in __import__("data").RECIPES if r["target"] == item["key"]]
    if not cands:
        return None
    want = CAUSE_TO_HOOK.get(cause)
    by_hook = [r for r in cands if r["hook_type"] == want]
    pool = by_hook or cands
    # 年龄适配
    aged = [r for r in pool
            if r["fits"]["age_months"][0] <= child["age_months"] <= r["fits"]["age_months"][1]]
    pool = aged or pool
    # 前置词满足度：孩子已知词里命中越多越优先
    pool = sorted(pool, key=lambda r: (-len(set(r["prereq"]) & set(child["known"])), r["id"]))
    return pool[0]


# ---------- 话术渲染（按错因给"老人能说的三句话"） ----------
def render_guide(item, child, cause, recipe):
    if not recipe:
        return {"say": "这题我这边还没有现成讲法", "ask": "", "check": ""}
    say = recipe["hook"]
    if cause == "word_confusion":
        ask = f"你刚才写的是 {item['raw']}，我们看看 {item['key']} 和它差在哪？"
        check = f"再问一遍：{recipe['one_liner']} 里该填哪个？"
    elif cause == "vocab_unknown":
        ask = "这个字/词你以前见过吗？（没见过就直接告诉他）"
        check = f"让他跟着说一遍：{recipe['one_liner']}"
    elif cause == "grammar_form":
        ask = "这句话里说的是一个还是好几个？是“我”还是“他”？"
        check = f"让他把整句再说一遍：{recipe['one_liner']}"
    elif cause == "spelling_phonics":
        ask = "我们一起把声音拉长一点，听听是这个音吗？"
        check = f"让他重写/重读一遍：{recipe['one_liner']}"
    elif cause == "comprehension":
        ask = "这道题让你干什么？你先用自己的话说一遍。"
        check = f"读一遍题干，再问：{recipe['one_liner']}"
    else:  # careless
        ask = "我们不看刚才写的，重新做一遍好吗？"
        check = "让他自己检查一遍，再对答案"
    return {"say": say, "ask": ask, "check": check}


def render_guide_by_item(item, child, recipe):
    """S1 没有错因，只能按题面套模板 —— 这一步就是 S1 与 S2 的差别所在。"""
    if not recipe:
        return {"say": "无配方", "ask": "", "check": ""}
    return {"say": recipe["hook"], "ask": "这道题你会做吗？", "check": f"让他说一遍：{recipe['one_liner']}"}


# ---------- 三条策略 ----------
def s0_answer_only(item, child):
    return {
        "strategy": "S0_只给答案",
        "cause": None, "obstacle": None,
        "recipe_id": None, "hook_type": None,
        "guide": {"say": f"答案是 {item['key']}。", "ask": "", "check": "让他记住这个答案"},
    }


def s1_recipe_by_stem(item, child):
    from data import RECIPES
    cands = [r for r in RECIPES if r["target"] == item["key"]]
    recipe = cands[0] if cands else None
    return {
        "strategy": "S1_按题配配方",
        "cause": None, "obstacle": None,
        "recipe_id": recipe["id"] if recipe else None,
        "hook_type": recipe["hook_type"] if recipe else None,
        "guide": render_guide_by_item(item, child, recipe),
    }


def s2_diagnose_then_match(item, child):
    cause, obstacle, why = diagnose_rule(item, child)
    recipe = select_recipe(item, child, cause)
    return {
        "strategy": "S2_诊断后配配方",
        "cause": cause, "obstacle": obstacle, "why": why,
        "recipe_id": recipe["id"] if recipe else None,
        "hook_type": recipe["hook_type"] if recipe else None,
        "guide": render_guide(item, child, cause, recipe),
    }


STRATEGIES = [s0_answer_only, s1_recipe_by_stem, s2_diagnose_then_match]
