# -*- coding: utf-8 -*-
"""离线评测数据：题目 / 孩子档案 / 错答真值 / 讲法配方。

标注原则（刻意写在最前，避免后面自己糊弄自己）：
1. 错因只标"证据能支持"的，允许 1-2 个并列原因；既不许把话说满，也不许为了好打分只标一个。
2. 真值不是"标准答案"，是"一个有经验的老师看了这个错答会怎么归因"。
3. 全部 20 条由我（助手）手工标注，没有第二标注者 —— 这是本实验最大局限，报告里会明说。
"""

CAUSES = {
    "vocab_unknown":    "目标词/知识点没学过或记不住，缺挂靠点",
    "word_confusion":   "混词：形近、义近、同类词，或角色/部位/方位边界不清",
    "grammar_form":     "语法形态错：单复数、人称、时态、冠词",
    "spelling_phonics": "拼写或读音错：字母组合、平翘舌、声调、字形笔画",
    "comprehension":    "没读懂题目要求，或没抓住题干里的线索词",
    "careless":         "已经会了，粗心/看错/数错",
}

CHILDREN = {
    "c1": {"age_months": 78, "grade": 1, "interests": ["动物"],
           "known": ["lion", "jungle", "the", "is", "cat", "box", "my", "name", "a"]},
    "c2": {"age_months": 90, "grade": 2, "interests": ["恐龙", "汽车"],
           "known": ["apple", "yellow", "have", "book", "nose", "mouth", "mother", "father"]},
    "c3": {"age_months": 74, "grade": 1, "interests": ["公主"],
           "known": ["日", "大", "小", "水", "妈"]},
}

# 每题一个真实错答。subject: english / chinese
ITEMS = [
    # ---------- 英语 ----------
    {"id": "e01", "subject": "english", "grade": 1,
     "stem": "The lion is the ___ of the jungle.", "key": "king",
     "deps": ["king", "jungle"], "child": "c1", "raw": "queen",
     "gold": ["word_confusion"], "note": "king / queen 角色边界"},

    {"id": "e02", "subject": "english", "grade": 1,
     "stem": "I have two ___.", "key": "eyes",
     "deps": ["eye", "复数-s"], "child": "c2", "raw": "eye",
     "gold": ["grammar_form"], "note": "漏复数"},

    {"id": "e03", "subject": "english", "grade": 2,
     "stem": "Look at the ___. It is big.", "key": "elephant",
     "deps": ["elephant", "ph 发 /f/"], "child": "c2", "raw": "elefant",
     "gold": ["spelling_phonics"], "note": "ph 写成 f"},

    {"id": "e04", "subject": "english", "grade": 1,
     "stem": "This is my ___. She is a teacher.", "key": "mother",
     "deps": ["mother", "she 指女性"], "child": "c2", "raw": "father",
     "gold": ["word_confusion", "comprehension"], "note": "忽略 she 这条线索"},

    {"id": "e05", "subject": "english", "grade": 1,
     "stem": "The ___ is yellow.", "key": "banana",
     "deps": ["banana", "yellow"], "child": "c2", "raw": "apple",
     "gold": ["comprehension", "word_confusion"], "note": "没抓住 yellow"},

    {"id": "e06", "subject": "english", "grade": 1,
     "stem": "I ___ a book.", "key": "have",
     "deps": ["have", "I 用 have"], "child": "c2", "raw": "has",
     "gold": ["grammar_form"], "note": "第三人称单数形式串用"},

    {"id": "e07", "subject": "english", "grade": 1,
     "stem": "Touch your ___.", "key": "nose",
     "deps": ["nose"], "child": "c2", "raw": "mouth",
     "gold": ["word_confusion"], "note": "面部部位边界"},

    {"id": "e08", "subject": "english", "grade": 1,
     "stem": "It is ___ apple.", "key": "an",
     "deps": ["an", "元音前用 an"], "child": "c1", "raw": "a",
     "gold": ["grammar_form"], "note": "冠词元音规则"},

    {"id": "e09", "subject": "english", "grade": 2,
     "stem": "The cat is ___ the box.", "key": "in",
     "deps": ["in", "in / on 方位"], "child": "c1", "raw": "on",
     "gold": ["word_confusion"], "note": "方位介词边界"},

    {"id": "e10", "subject": "english", "grade": 1,
     "stem": "___ is your name?", "key": "What",
     "deps": ["What", "What / Who 问什么"], "child": "c1", "raw": "Who",
     "gold": ["word_confusion", "comprehension"], "note": "疑问词混"},

    # ---------- 语文识字 ----------
    {"id": "z01", "subject": "chinese", "grade": 1,
     "stem": "“日”字加一笔，可以变成哪个字？", "key": "目",
     "deps": ["日", "加笔位置"], "child": "c3", "raw": "田",
     "gold": ["word_confusion"], "note": "日/目/田 字形边界"},

    {"id": "z02", "subject": "chinese", "grade": 1,
     "stem": "“妈”字的部首是什么？", "key": "女",
     "deps": ["部首", "形声字"], "child": "c3", "raw": "马",
     "gold": ["word_confusion"], "note": "部首 vs 声旁"},

    {"id": "z03", "subject": "chinese", "grade": 1,
     "stem": "“大”的反义词是什么？", "key": "小",
     "deps": ["反义词", "大小是尺寸"], "child": "c3", "raw": "多",
     "gold": ["word_confusion", "comprehension"], "note": "尺寸维度 vs 数量维度"},

    {"id": "z04", "subject": "chinese", "grade": 1,
     "stem": "“上”字的第一笔是什么？", "key": "竖",
     "deps": ["笔顺规则"], "child": "c3", "raw": "横",
     "gold": ["comprehension"], "note": "没有笔顺概念，凭直觉答"},

    {"id": "z05", "subject": "chinese", "grade": 1,
     "stem": "“水”的拼音是？", "key": "shuǐ",
     "deps": ["sh 翘舌", "三声"], "child": "c3", "raw": "suǐ",
     "gold": ["spelling_phonics"], "note": "平翘舌"},

    {"id": "z06", "subject": "chinese", "grade": 1,
     "stem": "下面哪个字是木字旁？树 / 林 / 森", "key": "树",
     "deps": ["木字旁", "偏旁位置"], "child": "c3", "raw": "林",
     "gold": ["word_confusion"], "note": "木字旁 vs 两个木"},

    {"id": "z07", "subject": "chinese", "grade": 1,
     "stem": "“爸”字一共有几画？", "key": "8",
     "deps": ["笔画计数"], "child": "c3", "raw": "7",
     "gold": ["careless", "comprehension"], "note": "数漏，或不会数"},

    {"id": "z08", "subject": "chinese", "grade": 1,
     "stem": "“日”的拼音是？", "key": "rì",
     "deps": ["四声"], "child": "c3", "raw": "rí",
     "gold": ["spelling_phonics"], "note": "声调"},

    {"id": "z09", "subject": "chinese", "grade": 1,
     "stem": "“木”字加一笔可以变成哪个字？", "key": "本",
     "deps": ["加笔位置"], "child": "c3", "raw": "林",
     "gold": ["word_confusion", "comprehension"], "note": "理解成“加一个木”"},

    {"id": "z10", "subject": "chinese", "grade": 1,
     "stem": "“猫”字的拼音是？", "key": "māo",
     "deps": ["一声"], "child": "c3", "raw": "máo",
     "gold": ["spelling_phonics"], "note": "声调"},
]

# ---------- 讲法配方（讲法，不是答案） ----------
# hook_type: contrast(辨析) / analogy(挂靠) / chant(句型韵律) / phonics(拆音) / scene(情境) / check(自检)
# 每条 = 目标词 × 一种讲法 × 适用月龄 × 前置词 × 老人可说的首句
RECIPE_SEEDS = {
    "king": [("contrast", "国王和王后都戴王冠，男的是 king，女的是 queen", "The king wears a crown.", (60, 96), ["lion"]),
             ("analogy", "狮子是丛林之王——它一吼，大家都听它的", "A lion is the king of the jungle.", (60, 96), ["lion", "jungle"])],
    "eyes": [("chant", "一只眼睛 eye，两只眼睛就加 s —— eyes", "One eye, two eyes.", (60, 96), ["eye"])],
    "elephant": [("phonics", "ph 两个字母一起读 /f/，像 phone 一样", "ph says /f/: elephant.", (72, 108), [])],
    "mother": [("contrast", "she 是“她”，所以是妈妈 mother，不是爸爸 father", "She is my mother.", (60, 96), [])],
    "banana": [("scene", "黄色的、弯弯的、要剥皮的——那是 banana", "The banana is yellow.", (60, 96), ["yellow"])],
    "have": [("chant", "I 用 have，he/she 才用 has：I have, he has", "I have a book. He has a book.", (66, 108), [])],
    "nose": [("scene", "指一指鼻子——鼻子在上面，嘴巴在下面", "Touch your nose.", (60, 96), [])],
    "an": [("chant", "apple 开头是 a-e-i-o-u，遇到它们用 an", "An apple, an egg.", (66, 108), ["apple"])],
    "in": [("contrast", "在盒子里面是 in，在盒子上面是 on", "The cat is in the box.", (66, 108), ["box"])],
    "What": [("contrast", "问“是什么”用 What，问“是谁”才用 Who", "What is your name?", (66, 108), ["name"])],
    "目": [("contrast", "“日”中间再加一横，就变成眼睛的“目”", "日 → 目", (60, 96), ["日"])],
    "女": [("contrast", "“妈”是女字旁，“马”只是它的读音", "妈 = 女 + 马", (60, 96), ["妈"])],
    "小": [("contrast", "“大”说的是大小，“多”说的是多少，不是一回事", "大 ↔ 小", (60, 96), ["大"])],
    "竖": [("scene", "写“上”先竖再横——竖是最先落笔的那一下", "上：竖、横、横", (60, 96), [])],
    "shuǐ": [("phonics", "sh 要翘舌，像“是”的开头，不是“四”", "shuǐ", (60, 96), ["水"])],
    "树": [("contrast", "“树”的木在左边，是木字旁；“林”是两个木并排", "树：木在左", (60, 96), [])],
    "8": [("check", "一个部件一个部件数，数完再数一遍", "爸：父(4) + 巴(4)", (60, 96), [])],
    "rì": [("phonics", "“日”读第四声，往下掉：rì", "rì", (60, 96), ["日"])],
    "本": [("contrast", "“木”下面加一横，是本子的“本”，不是再加一个木", "木 → 本", (60, 96), [])],
    "māo": [("phonics", "“猫”是第一声，平平的：māo", "māo", (60, 96), [])],
}


def build_recipes():
    out = []
    for target, rows in RECIPE_SEEDS.items():
        for i, (hook_type, hook, one_liner, age, prereq) in enumerate(rows):
            out.append({
                "id": f"r_{target}_{hook_type}_{i}",
                "target": target,
                "hook_type": hook_type,
                "hook": hook,
                "one_liner": one_liner,
                "fits": {"age_months": age},
                "prereq": prereq,
                "evidence": {"trials": 0, "learned": 0},
            })
    return out


RECIPES = build_recipes()
