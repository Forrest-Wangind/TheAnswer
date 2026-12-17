#!/usr/bin/env python3
"""意图槽位抽取：从问题中提取可比较的结构化槽位。

设计原则（对应架构文档 4.6 第③层"意图槽位校验"）：
- 输出模态 = 封闭受控词表 → 规则最长匹配，最可靠
- 意图动作 = 封闭受控词表 → 同上
- 核心实体 = 开放集合 → jieba 分词 + 英文词，靠停用词/词性过滤
- 词表外置为常量字典，便于按领域配置，不硬编码进逻辑

槽位冲突是"硬否决信号"：即便 reranker 分数高，只要关键槽位冲突，
就应判为不同意图——这正是纯向量/reranker 做不到的部分。
"""
import re

import jieba

import cilin_syn
import cedict_gloss

# ---------- 受控词表（可配置） ----------
# 输出模态：一个动作"产出什么形态的东西"
MODALITY_LEXICON = {
    "video": ["视频", "影片", "短片", "录像", "动画", "影视", "片子", "影像", "视屏",
              "video", "clip", "movie", "film", "animation"],
    "text": ["文本", "对话", "聊天", "文字", "文章", "文案", "段落", "台词", "聊天记录",
             "对话记录", "text", "dialogue", "chat", "message"],
    "image": ["图片", "图像", "照片", "插画", "海报", "绘画", "画作", "image", "picture", "photo"],
    "audio": ["音频", "语音", "音乐", "配音", "录音", "歌曲", "audio", "speech", "music"],
    "code": ["代码", "程序", "脚本", "源码", "code", "script", "program"],
    "data": ["表格", "数据表", "文档", "报告", "ppt", "幻灯片", "excel", "csv"],
}

# 意图动作：想让系统做什么
INTENT_LEXICON = {
    "generate": ["生成", "制作", "创作", "写出", "写一段", "帮我写", "画", "做一段", "产出",
                 "generate", "create", "make", "write", "produce"],
    "explain": ["讲明白", "讲解", "解释", "说明", "怎么讲", "如何理解", "是什么意思", "什么意思",
                "为什么", "怎么办", "如何", "explain", "why", "how"],
    "query": ["是谁", "是什么", "有哪些", "多少", "查", "搜索", "推荐", "	list", "what", "who", "which"],
    "translate": ["翻译", "译成", "translate", "translation"],
}

# 停用词：不应当作实体的通用词（中英）
STOPWORDS = {
    # 中文
    "使用", "用", "和", "与", "组合", "生成", "制作", "一段", "一个", "怎么", "如何", "什么",
    "孩子", "小孩", "宝宝", "娃", "请", "帮我", "下的", "这个", "那个", "可以", "能不能",
    "怎么教", "怎么办", "总", "老", "分不清", "搞混", "问题", "东西", "一些", "进行",
    "便于", "理解", "易懂", "通俗", "通俗易懂", "简单", "清楚", "明白", "容易", "帮助",
    "适合", "给", "让", "使", "过程中", "方式", "方法", "技巧", "建议",
    # 泛化对象词：在"用X生成视频理解单词"这类句式里是描述对象的泛词，
    # 不是可区分的核心实体。若不过滤，两边共享"单词"会掩盖真正的实体差异
    # （prince vs king/queen），导致软冲突漏报。
    "单词", "词汇", "意思", "含义", "释义", "这些", "那些",
    # 描述性/修饰性泛词：在"便于孩子区分""英文第三人称"里是修饰语，
    # 不是可区分的实体。
    "区分", "英文", "中文", "学习", "掌握",
    # 英文
    "using", "use", "with", "and", "a", "the", "of", "to", "for", "in", "on", "generate",
    "make", "create", "write", "some", "one", "how", "what", "why", "is", "are", "can",
}


# ---------- 概念归一（实例/别名 → 上位概念） ----------
# 作用：he/she 是"第三人称代词"的实例，答案可共用；但 prince 与 king/queen
# 是并列的具体词，不可共用。若只看字面实体，两者都会被判"无交集→冲突"，
# 无法区分。这里把已知的实例/别名显式映射到上位概念，再比较概念集合。
# 词表外置可配置；未命中的实体保持原样（如 prince、king、queen）。
CONCEPT_ALIASES = {
    "第三人称代词": "人称代词",
    "第三人称": "人称代词",
    "代词": "人称代词",
    "he": "人称代词", "she": "人称代词", "his": "人称代词", "her": "人称代词",
    "him": "人称代词", "they": "人称代词", "them": "人称代词", "it": "人称代词",
    "you": "人称代词", "we": "人称代词", "i": "人称代词", "me": "人称代词",
    # 中英对照：同一词的中英文表述归一到同一概念键（英文小写作键）。
    # 注意只映射"单个词 ↔ 其对应中文"，不做上位泛化——
    # 否则 prince 若泛化成"王室"，会和 king/queen 误判同类。
    "prince": "王子", "王子": "王子",
    "princess": "公主", "公主": "公主",
    "king": "国王", "国王": "国王",
    "queen": "王后", "王后": "王后",
}


def normalize_entities(entities):
    """把实体归一到上位概念，用于语义级的重叠判断。"""
    return {CONCEPT_ALIASES.get(e.lower(), e) for e in entities}


# ---------- 跨语言实体对齐（英文 → 中文 → 同义归一） ----------
# 动机：向量/reranker 分不开"语义相邻但不同"的词（prince vs 国王 都给 0.99）。
# 把英文实体先翻成中文，字面就明确可比（王子 ≠ 国王）。
# 但翻译只做了"统一语言"，仍需一层中文同义归一（happy→快乐，问题写"开心"）。
TRANSLATE_REPO = "Helsinki-NLP/opus-mt-en-zh"

# 中文同义归一：主查《同义词词林》(cilin_syn，4.5 万词 / 1 万个同义簇，
# 仅取 '=' 严格同义关系，'#'同类、'@'相关一律不合并)。
# 下面这张小表只作兜底：词林未收录的词（领域新词、口语词）才回退到它。
ZH_SYNONYM = {
    "快乐": "开心", "高兴": "开心", "愉快": "开心", "开心": "开心",
    "悲伤": "难过", "伤心": "难过", "难过": "难过",
    "教师": "老师", "老师": "老师",
    "美丽": "漂亮", "好看": "漂亮", "漂亮": "漂亮",
    "书本": "书", "书": "书",
}

_TRANSLATOR = None  # (tokenizer, model) 懒加载缓存，避免拖慢模块导入


def _load_translator():
    global _TRANSLATOR
    if _TRANSLATOR is None:
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        print(f"[translate] loading {TRANSLATE_REPO} ...", flush=True)
        tok = AutoTokenizer.from_pretrained(TRANSLATE_REPO)
        model = AutoModelForSeq2SeqLM.from_pretrained(TRANSLATE_REPO)
        model.eval()
        _TRANSLATOR = (tok, model)
    return _TRANSLATOR


def _clean_translation(s):
    """清洗单词翻译的 artifact：'快乐快乐'→'快乐'、'K 国王'→'国王'。"""
    s = s.strip()
    s = re.sub(r"\b[A-Za-z]\b", "", s).strip()  # 去掉孤立字母残留
    m = re.match(r"^(.+?)\1+$", s)              # 连续重复块
    if m:
        s = m.group(1)
    parts = [p for p in s.split() if p]          # 空格分隔的重复
    if len(parts) > 1 and len(set(parts)) == 1:
        s = parts[0]
    return s.strip()


def _is_english(e):
    return bool(re.fullmatch(r"[a-z]+", e.lower()))


def _mt_translate(word):
    """单词级 MT 兜底。只作最后手段：opus-mt 对孤立单词常吐垃圾（weird→"发"），
    这里做最低质检——非纯汉字或长度不足一律丢弃，交回上层按原样处理。"""
    try:
        tok, model = _load_translator()
        import torch
        with torch.no_grad():
            ids = model.generate(**tok(word, return_tensors="pt"),
                                 max_new_tokens=16, num_beams=4)
        s = _clean_translation(tok.decode(ids[0], skip_special_tokens=True))
    except Exception as exc:  # 模型缺失/推理失败一律回退
        print(f"[translate] fallback for {word!r}: {type(exc).__name__}: {exc}", flush=True)
        return None
    if not re.fullmatch(r"[\u4e00-\u9fff]{2,}", s or ""):
        return None
    return s


_ALIGN_CACHE = {}


def _align_one(e, translate=True):
    """把单个实体对齐成候选集合，同时记录走的是哪条路径（供人工审核）。

    via 取值：self=无需对齐 / alias=概念别名 / cedict=词典反查
             / mt=神经翻译兜底 / none=英文但两种手段都没拿到译文
    """
    key = (e, bool(translate))
    if key in _ALIGN_CACHE:
        return _ALIGN_CACHE[key]

    c = CONCEPT_ALIASES.get(e.lower(), e)  # 先过已知别名，免去翻译开销
    via = "alias" if c != e else "self"
    cands = {c}
    if translate and _is_english(c):
        # 词典反查优先：确定性、无幻觉。实测 MT 单词级故障率约 1/6。
        zh = cedict_gloss.zh_candidates(c)
        if zh:
            cands |= zh
            via = "cedict"
        else:
            mt = _mt_translate(c)
            if mt:
                cands.add(mt)
                via = "mt"
            else:
                via = "none"
    # 同义归一：把每个候选展开成"同义簇键"。用簇键而非代表词，
    # 多义词不会被压成单键，也不会因代表词选择不同而漏判。
    # 单字（如"奇""乐"）多义严重，不展开簇，只保留字面相等。
    for w in list(cands):
        if len(w) >= 2:
            cands |= cilin_syn.cluster_keys(w)
    for w in list(cands):                 # 词林未收录 → 退回手写兜底表
        if not cilin_syn.has(w):
            alt = ZH_SYNONYM.get(w)
            if alt and alt != w:
                cands.add(alt)
                cands |= cilin_syn.cluster_keys(alt)

    _ALIGN_CACHE[key] = (cands, via)
    return cands, via


def translate_entities(entities, translate=True):
    """把实体集合对齐到"同一语言 + 同一概念"，用于跨语言等价判断。

    顺序：概念别名 → 英文查词典反查中文译名（不可靠时才退到 MT）
          → 词林同义展开 → 手写表兜底。
    任何一步失败都回退原样，绝不因对齐问题抛错中断判定。
    """
    out = set()
    for e in entities:
        cands, _ = _align_one(e, translate)
        out |= cands
    return out


def trace_entities(entities, translate=True):
    """返回逐实体的对齐轨迹，供人工审核"翻译成了什么、走了哪条路"。"""
    rows = []
    for e in sorted(entities):
        cands, via = _align_one(e, translate)
        rows.append({
            "src": e,
            "via": via,
            "norm": sorted(k for k in cands if not k.startswith("§")),
            "clusters": sorted(k[1:] for k in cands if k.startswith("§")),
        })
    return rows


def _match_lexicon(text, lexicon):
    """在受控词表中做最长匹配，返回匹配到的规范键集合。"""
    low = text.lower()
    found = set()
    for canonical, terms in lexicon.items():
        for term in terms:
            if term.lower() in low:
                found.add(canonical)
                break
    return found


def extract_modality(text):
    """抽取输出模态槽位；可返回多个（如"图文"）。无匹配返回空集。"""
    return _match_lexicon(text, MODALITY_LEXICON)


def extract_intent(text):
    """抽取意图动作槽位。"""
    return _match_lexicon(text, INTENT_LEXICON)


def extract_entities(text):
    """抽取核心实体（开放集合）。英文词 + jieba 中文词，过滤停用词与标点。"""
    # 模态词/意图词属于槽位值，不应混进实体集污染对比
    slot_terms = {t.lower() for terms in MODALITY_LEXICON.values() for t in terms}
    slot_terms |= {t.lower() for terms in INTENT_LEXICON.values() for t in terms}
    entities = set()
    # 英文词（2 字符以上）
    for w in re.findall(r"[A-Za-z]{2,}", text):
        lw = w.lower()
        if lw not in STOPWORDS and lw not in slot_terms:
            entities.add(lw)
    # 中文词：jieba 分词，长度>=2，过滤停用词与槽位词
    for w in jieba.lcut(text):
        if (re.fullmatch(r"[\u4e00-\u9fff]{2,}", w)
                and w not in STOPWORDS and w not in slot_terms):
            entities.add(w)
    # 去掉被更长"中文"实体包含的短词（如"虚拟语气"含"语气"）；
    # 英文词不做子串过滤——否则 he 会被 she 吞掉。
    result = set()
    for e in entities:
        is_zh = bool(re.fullmatch(r"[\u4e00-\u9fff]+", e))
        if not is_zh:
            result.add(e)
            continue
        if not any(o != e and bool(re.fullmatch(r"[\u4e00-\u9fff]+", o))
                   and e in o for o in entities):
            result.add(e)
    return result


def extract_all(text):
    return {
        "modality": sorted(extract_modality(text)),
        "intent": sorted(extract_intent(text)),
        "entities": sorted(extract_entities(text)),
    }


def compare_slots(q1_slots, q2_slots):
    """对比两组槽位，返回冲突清单与判定信号。

    冲突分三档严重度：
    - modality 冲突：硬冲突（产出形态不同，答案几乎不能共用）
    - intent 冲突：硬冲突（做什么不同）
    - entity 不重叠：软信号（实体不同未必意图不同，如"代词分不清"vs"he/she怎么教"）
    """
    conflicts = []
    s1, s2 = q1_slots, q2_slots
    # 输出模态：两边都识别到且无交集 → 硬冲突
    m1, m2 = set(s1["modality"]), set(s2["modality"])
    if m1 and m2 and not (m1 & m2):
        conflicts.append({"slot": "modality", "severity": "hard",
                          "q1": sorted(m1), "q2": sorted(m2)})
    # 意图：两边都识别到且无交集 → 硬冲突
    i1, i2 = set(s1["intent"]), set(s2["intent"])
    if i1 and i2 and not (i1 & i2):
        conflicts.append({"slot": "intent", "severity": "hard",
                          "q1": sorted(i1), "q2": sorted(i2)})
    # 实体：都不为空且无交集 → 信号强度取决于意图。
    # generate 意图下，实体就是"被生成的内容本身"：用 prince 生成的视频
    # 与用 king/queen 生成的视频不是同一份答案，不可共用 → 硬冲突。
    # explain/query 意图下，实体多为举例或话题（如 he/she vs his/her 都归入
    # "第三人称代词怎么教"），答案可共用 → 软信号。
    e1, e2 = set(s1["entities"]), set(s2["entities"])
    # 跨语言对齐：英文实体先翻成中文、再过同义归一，然后比较重叠。
    # 这让 happy↔开心 落成同一中文词（同类），prince↔国王 落成"王子 vs 国王"
    # （不同类）——向量模型对后者会误判 0.99，翻译对齐能拆开。
    c1, c2 = translate_entities(e1), translate_entities(e2)
    if e1 and e2 and not (c1 & c2):
        i1, i2 = set(s1["intent"]), set(s2["intent"])
        gen = "generate" in (i1 | i2)
        conflicts.append({"slot": "entities", "severity": "hard" if gen else "soft",
                          "q1": sorted(e1), "q2": sorted(e2),
                          # 展示时滤掉 "§编码" 形式的同义簇键，只留可读词
                          "q1_norm": sorted(k for k in c1 if not k.startswith("§")),
                          "q2_norm": sorted(k for k in c2 if not k.startswith("§"))})
    hard = any(c["severity"] == "hard" for c in conflicts)
    # 归一后的可读实体（滤掉 §簇键）：无论是否冲突都返回，便于人工审核
    norm = {"q1": sorted(k for k in c1 if not k.startswith("§")),
            "q2": sorted(k for k in c2 if not k.startswith("§"))}
    return {"conflicts": conflicts, "hard_conflict": hard, "entities_norm": norm,
            "signal": "不同类" if hard else ("需人工确认" if conflicts else "槽位无冲突")}


if __name__ == "__main__":
    tests = [
        ("使用king、queen组合生成一段视频", "使用king, queen生成一段文本对话"),
        ("虚拟语气怎么讲", "虚拟语气练习题"),
        ("孩子he/she总搞混怎么教", "娃老把his说成her怎么办"),
    ]
    for q1, q2 in tests:
        s1, s2 = extract_all(q1), extract_all(q2)
        c = compare_slots(s1, s2)
        print(f"\n=== {q1}\n    {q2}")
        print("  Q1 槽位:", s1)
        print("  Q2 槽位:", s2)
        print("  对比:", c["signal"], "冲突:", c["conflicts"])
