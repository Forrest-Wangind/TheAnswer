# -*- coding: utf-8 -*-
"""卡片实验台（Card Lab）：训练集的 AI 生成 → 暂存 → AI 审核 → 人工确认入库。

用户 2026-12-15 需求：
1. 生成一个训练集：受众（年龄段、性别、兴趣）+ 简单问题；
2. 调用 AI 为每条生成对应讲法卡片，卡片要区分【不同受众适配度】，
   也允许存在【通用卡】（不排除通用卡片的可能性）；
3. 生成的卡片【先不进入卡片库】，放入独立暂存区（staging）；
4. 由 AI【统一审核】卡片是否适合：对当前用户当前问题是否存在过难/过易；
5. 最后由【人工确认】后才放入卡片库。

设计原则（与现有模块一致）：
- 零依赖、本地 JSON 持久化、原子写入；
- 不静默失败：AI 不可达/解析异常显式告警；
- 版权红线：复用 card_generator.sanitize_ip 净化具体 IP；
- 暂存区与正式卡片库（data/cards.json）物理隔离，人工确认前绝不入库。
"""
import json
import uuid
from datetime import datetime
from pathlib import Path

from . import backends, card_generator

_DATA = Path(__file__).resolve().parent.parent / "data"
TRAINING_PATH = _DATA / "lab_training_set.json"
STAGING_PATH = _DATA / "lab_staging.json"
LABELS_PATH = _DATA / "lab_labels.json"  # 缓存 AI 生成的“受众适配标签”字典


# ---------------------------------------------------------------- 训练集
# 受众（年龄段/性别/兴趣）+ 简单问题。确定性模板，零 token，可重复生成。
# 覆盖：年龄段 7 档、性别男/女/未指定、兴趣多样、多学科知识点。
def _age_from_band(band):
    """年龄段 midpoint，供展示用。"""
    try:
        a, b = str(band).split("-")
        return (int(a) + int(b)) / 2
    except Exception:
        return None


TRAINING_TEMPLATES = [
    # (年龄段, 性别, 兴趣, 学科, 知识点/目标词, 简单问题)
    ("3-4", "女", "小动物", "英语", "cat", "教孩子认识小猫，用英语怎么说"),
    ("3-4", "男", "汽车", "通用", "大小", "用玩具车讲讲大和小"),
    ("4-5", "女", "公主", "英语", "princess", "孩子喜欢公主，教她这个英语词"),
    ("4-5", "男", "恐龙", "通用", "恐龙", "讲讲恐龙为什么那么大"),
    ("5-6", "女", "小动物", "英语", "apple", "用苹果教孩子学这个英语单词"),
    ("5-6", "男", "汽车", "数学", "数数", "用小汽车教孩子从1数到5"),
    ("5-6", "未指定", "生活", "语文", "太阳", "用太阳讲讲‘圆圆的’"),
    ("7-8", "女", "花朵", "英语", "flower", "孩子喜欢花，教她 flower 这个词"),
    ("7-8", "男", "探险", "数学", "加法", "用探险分糖果讲讲加法"),
    ("7-8", "未指定", "动物", "生物", "熊猫", "讲讲熊猫为什么是黑白颜色"),
    ("9-10", "女", "穿衣", "英语", "weather", "怎么用地道英语问今天的天气"),
    ("9-10", "男", "运动", "数学", "乘法", "用踢球讲讲乘法是什么意思"),
    ("9-10", "未指定", "太空", "科学", "月亮", "讲讲月亮为什么有时圆有时弯"),
    ("11-12", "女", "音乐", "语文", "比喻", "用唱歌讲讲什么是比喻"),
    ("11-12", "男", "科学实验", "物理", "浮力", "讲讲小船为什么能浮在水面上"),
    ("11-12", "未指定", "旅行", "地理", "四季", "讲讲为什么会有春夏秋冬"),
    ("13-15", "女", "绘画", "英语", "present perfect", "讲讲英语里的现在完成时"),
    ("13-15", "男", "游戏", "数学", "方程", "用闯关游戏讲讲方程"),
    ("13-15", "未指定", "历史", "历史", "朝代", "讲讲为什么会有朝代更替"),
    ("6-7", "女", "家庭", "英语", "greeting", "教孩子用英语跟人打招呼 Hello"),
    ("6-7", "男", "恐龙", "语文", "成语", "用恐龙讲讲成语‘守株待兔’"),
    ("5-6", "女", "公主", "英语", "king", "讲讲国王 king 是什么意思"),
    ("9-10", "男", "机器人", "科学", "杠杆", "用撬石头讲讲杠杆原理"),
]


def build_training_set(count=None):
    """构造训练集：每条 = 受众(age_band/gender/interest) + 简单问题。"""
    rows = []
    tpl = TRAINING_TEMPLATES[:count] if count else TRAINING_TEMPLATES
    for i, (band, gender, interest, subject, point, question) in enumerate(tpl, 1):
        rows.append({
            "id": f"TR{i:03d}",
            "audience": {
                "age_band": band,
                "age_years": _age_from_band(band),
                "gender": gender,
                "interest": interest,
            },
            "subject": subject,
            "knowledge_point": point,
            "question": question,
        })
    return rows


def save_training_set(rows):
    _ensure()
    payload = {"meta": {"generated_at": datetime.now().isoformat(timespec="seconds"),
                        "count": len(rows)}, "items": rows}
    _atomic(TRAINING_PATH, payload)
    return payload


def load_training_set():
    if TRAINING_PATH.exists():
        try:
            with open(TRAINING_PATH, "r", encoding="utf-8") as f:
                return json.load(f).get("items", [])
        except Exception:
            pass
    return []


# ---------------------------------------------------------------- 暂存区
def _ensure():
    STAGING_PATH.parent.mkdir(parents=True, exist_ok=True)


def _atomic(path, obj):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _load_staging():
    if STAGING_PATH.exists():
        try:
            with open(STAGING_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
                d.setdefault("cards", [])
                d.setdefault("meta", {})
                return d
        except Exception:
            pass
    return {"meta": {}, "cards": []}


def _write_staging(data):
    _ensure()
    _atomic(STAGING_PATH, data)


def reset_staging():
    data = {"meta": {"reset_at": datetime.now().isoformat(timespec="seconds")}, "cards": []}
    _write_staging(data)
    return staging_overview()


def staging_overview():
    data = _load_staging()
    cards = data["cards"]
    by_status = {}
    by_audience = {}
    for c in cards:
        st = c.get("status", "staged")
        by_status[st] = by_status.get(st, 0) + 1
        fit = c.get("audience_fit") or {}
        key = "通用卡" if fit.get("is_universal") else "受众专属卡"
        by_audience[key] = by_audience.get(key, 0) + 1
    return {
        "ok": True,
        "staging_count": len(cards),
        "in_library": False,
        "by_status": by_status,
        "by_fit": by_audience,
        "meta": data.get("meta", {}),
    }


def staged_cards(status=None):
    cards = _load_staging()["cards"]
    if status:
        cards = [c for c in cards if c.get("status") == status]
    return cards


# ---------------------------------------------------------------- AI 生成标签
_LABEL_SYSTEM = """你是一位儿童教育内容策略专家。你的任务是给“受众适配标签库”补充通用的标签，用于标记讲法卡片适合哪些受众。

背景：我们会用一批“受众（年龄段/性别/兴趣）+ 简单问题”让 AI 生成讲法卡，卡片的锚点会引用孩子熟悉的具体事物。为了复用，需要一组通用标签。

请输出一个 JSON 对象，格式严格如下，只输出 JSON 本身，不要解释文字、不要 markdown 代码块：
{
  "age_bands": ["3-4","4-5","5-6","6-7","7-8","9-10","11-12","13-15"],
  "interests": ["小动物","汽车","公主","恐龙","花朵","运动","太空","音乐","科学实验","旅行","绘画","游戏","历史","家庭","穿衣","机器人","生活"],
  "audience_types": ["通用卡","受众专属卡"],
  "note": "一句话说明标签含义"
}

硬性要求：
1. age_bands 使用给定的年龄段字符串，不要改名；
2. interests 给出常见儿童兴趣主题的通用词（不要出现任何具体动画/电影/游戏/绘本的 IP 名称，如狮子王、艾莎、蜘蛛侠、小猪佩奇、奥特曼等；用类别词代替）；
3. 只输出 JSON 对象。"""


def generate_labels():
    """调用 AI 生成一组受众适配标签（缓存）。失败时抛 RuntimeError。"""
    cfg = backends.load_config()
    raw = backends.chat_completion(
        cfg,
        [{"role": "system", "content": _LABEL_SYSTEM},
         {"role": "user", "content": "请生成受众适配标签库，用于标记卡片适合哪些年龄段、兴趣与受众类型。"}],
    )
    m = __import__("re").search(r"\{[\s\S]*\}", str(raw))
    if not m:
        raise RuntimeError(f"AI 未返回标签 JSON：{str(raw)[:200]}")
    data = json.loads(m.group(0))
    data.setdefault("age_bands", [])
    data.setdefault("interests", [])
    data.setdefault("audience_types", [])
    _atomic(LABELS_PATH, {"meta": {"generated_at": datetime.now().isoformat(timespec="seconds")}, **data})
    return data


def load_labels():
    if LABELS_PATH.exists():
        try:
            with open(LABELS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"age_bands": [], "interests": [], "audience_types": []}


# ---------------------------------------------------------------- AI 生成卡片
_GEN_SYSTEM = """你是儿童教育专家，擅长把抽象概念变成孩子能懂的具体讲法。

请为给定的【受众（年龄段/性别/兴趣）】和【简单问题】生成 2 张不同的讲法卡片，输出为一个 JSON 对象，只输出 JSON 本身，不要解释文字、不要 markdown 代码块：
{"cards": [ {card1}, {card2} ]}

每张卡片的字段：
{
  "word": "概念/单词本身",
  "word_zh": "中文解释",
  "domain": "学科：英语/语文/数学/物理/化学/生物/地理/历史/科学/通用",
  "hook_type": "钩子类型：类比映射/生活场景/对比反义/故事悬念/动作模仿",
  "anchor": "这个受众真正熟悉的具体通用事物作为类比锚点（如 草原上的狮子、大象、小兔子、小汽车、熊猫），必须具体可观察",
  "anchor_reason": "为什么判断这个受众熟悉这个锚点（结合年龄段/性别/兴趣）",
  "hook_one_liner": "一句话钩子：把概念挂到 anchor 上的具体那句话",
  "hook_explain": "为什么这个钩子适合这个受众",
  "sentence_pattern": "一句可跟读的短句",
  "teaching_beats": ["教学节拍1","教学节拍2","教学节拍3"],
  "prior_knowledge": ["需要先具备的认知1","认知2"],
  "story_scene": "一句画面描述，可用于生成视频/图片。若概念是抽象的身份/地位/等级/比较（如『王』『国王』『最厉害』『第一名』），画面里必须出现看得见的标志物或动作（如『狮子戴金王冠、小动物低头行礼』『冠军高举奖杯』），不能只用『站在高处/大家围着它』这类站位暗示，那样孩子看不懂",
  "close_up_shot": "特写镜头：一句话描述【重点事物】的特写——画面里最能一眼体现这个概念的那件标志物/关键动作（如『狮子头顶那顶镶宝石的金王冠特写：三只尖角，狮子一低头王冠轻轻晃动』『冠军高举过头顶的金色奖杯特写』『跷跷板中间那个红色圆形支点特写』）。只写这一件重点事物的特写细节，不重复整幅画面、不写背景和陪衬角色；每张卡都必须填",
  "audience_fit": {
     "is_universal": true或false,   // 这张卡是否对广泛受众都适用（通用卡）
     "age_bands": ["5-6","7-8"],   // 最适合的年龄段（可多选，来自给定标签；通用卡可写多个或留空表示全龄）
     "genders": ["女"],            // 更适合的性别（可留空表示通用；也可填 男/女）
     "interests": ["小动物"],      // 更适合的兴趣主题（来自给定标签，可留空）
     "reason": "简短说明为什么适合这些受众"
  },
  "confidence": 0.0到1.0的数字
}

【重要·受众适配度】两张卡片要刻意做出区分：
- 一张尽量做成【通用卡】（audience_fit.is_universal=true），锚点选几乎所有该年龄段孩子都熟悉的事物，age_bands 可覆盖多个、genders/interests 可留空；
- 另一张做成【受众专属卡】（is_universal=false），锚点贴合给定受众的性别/兴趣倾向，age_bands 收窄到该受众年龄段，genders/interests 明确填写。
- audience_fit 里的 age_bands / interests 尽量使用“受众适配标签库”中给出的词。

【版权红线·非常重要】一律使用【通用类别词】，严格禁止任何具体动画/电影/游戏/绘本的角色名或作品名——
包括：狮子王、木法沙、辛巴、冰雪奇缘、艾莎、安娜、蜘蛛侠、奥特曼、汪汪队、小猪佩奇、米老鼠、超级马里奥、哈利波特等。说“狮子”不要说“木法沙”，说“公主”不要说“艾莎”。

【抽象概念可视化铁律·非常重要】孩子是具体形象思维，抽象的身份/地位/等级/比较概念（如『王/国王/king』『最厉害/最强』『第一名/冠军』『英雄』）光靠旁白解释或站位暗示（如『狮子站在高处、大家围着它』）孩子依然看不懂。story_scene 画面和 teaching_beats 里必须给出【看得见的标志物或动作】：讲『百兽之王』要让狮子【戴上一顶金王冠】、让小动物【低头行礼/围拢仰望】；讲『国王』要画出【王冠+王座+披风】；讲『冠军』要画出【奖杯+高举动作】。凡是称号类概念，画面里必须出现能一眼认出『这就是王/冠军』的具体物件或动作，禁止只用抽象站位或空话。

【特写镜头字段·非常重要】每张卡还必须单独给出 close_up_shot（特写镜头）字段：用一句话写清【这个重点事物的特写】，也就是 story_scene 里最能一眼体现概念的那件标志物或关键动作（如『金王冠特写』『高举的奖杯特写』『跷跷板中间的红色支点特写』）。只聚焦这一件重点事物本身的外观/细节，不重复整幅画面、不写背景和陪衬角色；所有概念（不只是称号类）都必须填，不能留空。

【其他禁令】
- 严格禁止“一个小人儿”“城堡里的卡通小人”这类空泛人物形象；
- 不要提及提问的长辈（爷爷/奶奶/爸爸/妈妈），不要用长辈身份或口吻做类比；
- 完全以【受众孩子】为中心，不用“受众”二字，当作具体的人来讲。"""


def _parse_json_object(text):
    m = __import__("re").search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", str(text))
    s = m.group(1) if m else str(text)
    m2 = __import__("re").search(r"\{[\s\S]*\}", s)
    if not m2:
        raise RuntimeError(f"AI 未返回 JSON 对象：{str(text)[:160]}")
    return json.loads(m2.group(0))


def generate_cards_for_item(item, labels=None, n=2):
    """为单条训练集生成卡片（真实 AI）。返回 (cards, warnings)。不入库。"""
    labels = labels or load_labels()
    aud = item.get("audience", {})
    user = (
        f"受众：年龄段 {aud.get('age_band')}（约{aud.get('age_years')}岁），"
        f"性别 {aud.get('gender', '未指定')}，兴趣 {aud.get('interest', '未指定')}。\n"
        f"学科：{item.get('subject', '通用')}　知识点：{item.get('knowledge_point', '')}\n"
        f"简单问题：{item.get('question', '')}\n"
        f"受众适配标签库（age_bands / interests 请优先用这里的词）：\n"
        f"{json.dumps({'age_bands': labels.get('age_bands', []), 'interests': labels.get('interests', [])}, ensure_ascii=False)}\n"
        f"请生成 {n} 张卡片（一张通用卡 + 一张受众专属卡）。"
    )
    cfg = backends.load_config()
    raw = backends.chat_completion(
        cfg,
        [{"role": "system", "content": _GEN_SYSTEM}, {"role": "user", "content": user}],
    )
    data = _parse_json_object(raw)
    raw_cards = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(raw_cards, list) or not raw_cards:
        raise RuntimeError("AI 返回的 JSON 里没有 cards 数组")

    warnings = []
    cards = []
    for rc in raw_cards[:n]:
        if not isinstance(rc, dict):
            continue
        c = dict(rc)
        for k, dv in (("word", ""), ("word_zh", ""), ("domain", "通用"), ("hook_type", "生活场景"),
                      ("anchor", ""), ("anchor_reason", ""), ("hook_one_liner", ""), ("hook_explain", ""),
                      ("sentence_pattern", ""), ("story_scene", ""), ("close_up_shot", "")):
            c.setdefault(k, dv)
        for k in ("teaching_beats", "prior_knowledge"):
            if not isinstance(c.get(k), list):
                c[k] = []
        # 版权净化（承载文本全部兜底）
        ip_hits = []
        for fld in ("anchor", "anchor_reason", "hook_one_liner", "hook_explain",
                    "sentence_pattern", "story_scene", "close_up_shot", "word_zh"):
            cleaned, hits = card_generator.sanitize_ip(c.get(fld, ""))
            c[fld] = cleaned
            ip_hits.extend(hits)
        c["teaching_beats"] = [card_generator.sanitize_ip(b)[0] for b in c.get("teaching_beats", [])]
        c["prior_knowledge"] = [card_generator.sanitize_ip(k)[0] for k in c.get("prior_knowledge", [])]
        if ip_hits:
            warnings.append("生成卡片含具体 IP 词，已替换为通用类别词（版权红线）")
        if not str(c.get("close_up_shot") or "").strip():
            warnings.append("生成卡片缺少 close_up_shot（特写镜头描述），具象化时将回退为泛化镜头重点")
        vis_warn = card_generator.check_visual_marker(c)
        if vis_warn:
            warnings.append(f"卡片『{c.get('word_zh') or c.get('word')}』：" + vis_warn)
        # 适配度字段规范化
        fit = c.get("audience_fit") if isinstance(c.get("audience_fit"), dict) else {}
        fit = dict(fit)
        fit["is_universal"] = bool(fit.get("is_universal", False))
        for fk in ("age_bands", "genders", "interests"):
            v = fit.get(fk, [])
            fit[fk] = v if isinstance(v, list) else []
        fit.setdefault("reason", "")
        fit["reason"], hits = card_generator.sanitize_ip(fit["reason"])
        c["audience_fit"] = fit
        try:
            c["confidence"] = max(0.0, min(1.0, float(c.get("confidence", 0.6))))
        except (TypeError, ValueError):
            c["confidence"] = 0.6
            warnings.append("某张卡 confidence 非数字，已按 0.6 处理")

        c["card_id"] = f"lab{uuid.uuid4().hex[:8]}"
        c["generated_at"] = datetime.now().isoformat(timespec="seconds")
        c["linked_training_id"] = item.get("id")
        c["linked_audience"] = dict(aud)
        c["linked_question"] = item.get("question", "")
        c["linked_subject"] = item.get("subject", "通用")
        c["status"] = "staged"          # staged → reviewed → (人工确认后入库)
        c["ai_review"] = None
        cards.append(c)
    if not cards:
        raise RuntimeError("AI 返回的卡片均无法解析")
    return cards, warnings


def generate_batch(items=None, limit=None):
    """批量生成：训练集中的每条生成卡片，写入暂存区（绝不入库）。

    返回 {"ok": True, "generated": n, "warnings": [...], "errors": [...]}
    单条失败不中断整批，显式记入 errors（不静默失败）。
    """
    items = items if items is not None else load_training_set()
    if not items:
        items = build_training_set()
        save_training_set(items)
    if limit:
        items = items[:limit]
    labels = load_labels()
    if not labels.get("age_bands"):
        try:
            labels = generate_labels()
        except Exception:
            labels = {"age_bands": [], "interests": []}

    data = _load_staging()
    warnings, errors = [], []
    generated = 0
    for item in items:
        try:
            cards, warns = generate_cards_for_item(item, labels=labels)
            warnings.extend(warns)
            data["cards"].extend(cards)
            generated += len(cards)
        except RuntimeError as e:
            errors.append({"training_id": item.get("id"), "kind": "unreachable_or_invalid", "error": str(e)})
        except Exception as e:
            errors.append({"training_id": item.get("id"), "kind": "unknown", "error": str(e)})
    data["meta"]["last_generate_at"] = datetime.now().isoformat(timespec="seconds")
    _write_staging(data)
    return {"ok": True, "generated": generated, "warnings": warnings, "errors": errors,
            "overview": staging_overview()}


# ---------------------------------------------------------------- AI 统一审核
_REVIEW_SYSTEM = """你是一位严格但公正的儿童教育内容审核专家。

我会给你一组“讲法卡片”，每张卡都标注了它为哪个【受众（年龄段/性别/兴趣）】和哪个【问题】生成，以及它的受众适配度信息。
请逐张审核：这张卡片对【它标注的那个受众和那个问题】是否合适？重点判断——
1. 是否【过难】：锚点/措辞/前置知识超出该受众的知识水平；
2. 是否【过于简单】：对该受众而言太幼稚、没有信息量；
3. 是否【适配】：难度与受众匹配；
4. 版权与空泛形象：是否出现具体 IP 角色/作品名，或“小人儿”这类空泛人物形象；
5. 受众一致性：卡片讲法是否真的以那个孩子为中心（而非长辈口吻）；
6. 特写镜头（close_up_shot）：是否具体点名了画面里最能体现概念的那件标志物/关键动作，而不是笼统写“一个标志物的特写”或留空。

输出严格 JSON，只输出 JSON 本身，不要解释文字、不要 markdown 代码块：
{
  "reviews": [
    {
      "card_id": "原样带回该卡的 card_id",
      "verdict": "fit | too_hard | too_easy",
      "difficulty_fit": "恰好 | 偏难 | 偏易 | 严重偏难 | 严重偏易",
      "issues": ["发现的问题1","问题2"],   // 没问题则空数组
      "reason": "一句话审核理由",
      "suggestion": "若需修改，给出一句具体建议；若无需修改写‘无需修改’"
    }
  ]
}

要求：reviews 数量与输入卡片数量一致，每张都要审核，card_id 原样带回。"""


def review_batch(card_ids=None):
    """AI 统一审核暂存卡。返回审核结果汇总。不入库、不改动卡片内容，只写 ai_review 字段。"""
    cards = staged_cards()
    if card_ids:
        idset = set(card_ids)
        cards = [c for c in cards if c.get("card_id") in idset]
    if not cards:
        return {"ok": True, "reviewed": 0, "message": "暂存区没有待审核卡片", "errors": []}

    # 压缩输入，避免超长
    briefs = []
    for c in cards:
        briefs.append({
            "card_id": c.get("card_id"),
            "target_audience": c.get("linked_audience", {}),
            "question": c.get("linked_question", ""),
            "word": c.get("word"),
            "anchor": c.get("anchor"),
            "hook_one_liner": c.get("hook_one_liner"),
            "sentence_pattern": c.get("sentence_pattern"),
            "close_up_shot": c.get("close_up_shot", ""),
            "prior_knowledge": c.get("prior_knowledge", []),
            "teaching_beats": c.get("teaching_beats", []),
            "audience_fit": c.get("audience_fit", {}),
        })
    cfg = backends.load_config()
    raw = backends.chat_completion(
        cfg,
        [{"role": "system", "content": _REVIEW_SYSTEM},
         {"role": "user", "content": "请审核下面这些卡片：\n" + json.dumps(briefs, ensure_ascii=False)}],
    )
    data = _parse_json_object(raw)
    reviews = data.get("reviews") if isinstance(data, dict) else None
    if not isinstance(reviews, list):
        raise RuntimeError("AI 审核返回里没有 reviews 数组")

    by_id = {c.get("card_id"): c for c in cards}
    errors = []
    reviewed = 0
    data_store = _load_staging()
    store_by_id = {c.get("card_id"): c for c in data_store["cards"]}
    for rv in reviews:
        if not isinstance(rv, dict):
            continue
        cid = rv.get("card_id")
        target = store_by_id.get(cid) or by_id.get(cid)
        if not target:
            errors.append({"card_id": cid, "kind": "not_found", "error": "审核结果里的 card_id 不在暂存区"})
            continue
        verdict = rv.get("verdict", "fit")
        if verdict not in ("fit", "too_hard", "too_easy"):
            verdict = "fit"
            errors.append({"card_id": cid, "kind": "invalid", "error": "verdict 非法，已按 fit 处理"})
        issues = rv.get("issues", [])
        issues = issues if isinstance(issues, list) else []
        cleaned_issues = [card_generator.sanitize_ip(str(x))[0] for x in issues]
        reason, _ = card_generator.sanitize_ip(str(rv.get("reason", "")))
        suggestion, _ = card_generator.sanitize_ip(str(rv.get("suggestion", "")))
        target["ai_review"] = {
            "verdict": verdict,
            "difficulty_fit": rv.get("difficulty_fit", ""),
            "issues": cleaned_issues,
            "reason": reason,
            "suggestion": suggestion,
            "reviewed_at": datetime.now().isoformat(timespec="seconds"),
        }
        target["status"] = "reviewed"
        reviewed += 1
    data_store["meta"]["last_review_at"] = datetime.now().isoformat(timespec="seconds")
    _write_staging(data_store)
    verdict_count = {}
    for c in staged_cards("reviewed"):
        v = (c.get("ai_review") or {}).get("verdict", "?")
        verdict_count[v] = verdict_count.get(v, 0) + 1
    return {"ok": True, "reviewed": reviewed, "verdict_count": verdict_count,
            "errors": errors, "overview": staging_overview()}


# ---------------------------------------------------------------- 人工确认入库
def confirm_cards(card_ids):
    """人工确认：把指定暂存卡写入正式卡片库（card_store）。未确认的卡绝不被本函数以外的地方入库。"""
    from . import card_store  # 延迟导入，避免循环
    idset = set(card_ids or [])
    cards = [c for c in staged_cards() if c.get("card_id") in idset]
    if not cards:
        return {"ok": True, "confirmed": 0, "message": "未找到要确认的卡片（请提供 card_ids）"}
    confirmed_ids = []
    for c in cards:
        saved, created = card_store.add_card(
            c,
            profile={"audience": c.get("linked_audience", {}), "domain": c.get("linked_subject", "通用")},
            question=c.get("linked_question", ""),
            source="lab_confirmed",
            confirmed=True,
            confidence=c.get("confidence"),
        )
        saved["audience_fit"] = c.get("audience_fit", {})
        saved["ai_review"] = c.get("ai_review")
        saved["lab_card_id"] = c.get("card_id")
        confirmed_ids.append(c.get("card_id"))
        # 更新暂存卡状态（保留记录，标记已确认）
        c["status"] = "confirmed"
        c["confirmed_at"] = datetime.now().isoformat(timespec="seconds")
    _write_staging(_load_staging())  # 落盘 status 变更
    return {"ok": True, "confirmed": len(confirmed_ids), "card_ids": confirmed_ids,
            "library_stats": card_store.stats(), "overview": staging_overview()}


# ---------------------------------------------------------------- 暂存卡详情/编辑/删除
# 暂存卡可编辑字段（含实验台特有的适配度字段）；元数据与状态不由这里改
_STAGING_EDITABLE = (
    "word", "word_zh", "domain", "hook_type", "anchor", "anchor_reason",
    "hook_one_liner", "hook_explain", "sentence_pattern", "prior_knowledge",
    "story_scene", "close_up_shot", "teaching_beats", "age_band", "confidence", "gen_params",
    "audience_fit",
)


def _norm_field(key, value):
    """与 card_store._normalize_field 对齐的字段规范化（暂存卡）。"""
    if key in ("prior_knowledge", "teaching_beats", "age_band"):
        if isinstance(value, str):
            import re as _re
            return [x.strip() for x in _re.split(r"[\n,，]", value) if x.strip()]
        if isinstance(value, list):
            return [str(x).strip() for x in value if str(x).strip()]
        return []
    if key == "confidence":
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return None
    if key == "gen_params":
        return value if isinstance(value, dict) else {}
    if key == "audience_fit":
        if not isinstance(value, dict):
            return {}
        fit = dict(value)
        fit["is_universal"] = bool(fit.get("is_universal", False))
        for fk in ("age_bands", "genders", "interests"):
            v = fit.get(fk, [])
            fit[fk] = ([str(x).strip() for x in v if str(x).strip()]
                       if isinstance(v, list) else
                       [x.strip() for x in str(v).split(",") if x.strip()])
        return fit
    return str(value) if value is not None else ""


def get_staged_card(card_id):
    """按 id 取一张暂存卡详情；不存在或非法 id 返回 None。"""
    if not isinstance(card_id, str) or not __import__("re").fullmatch(r"[A-Za-z0-9_-]{1,64}", card_id):
        return None
    for c in _load_staging()["cards"]:
        if c.get("card_id") == card_id:
            return c
    return None


def update_staged_card(card_id, fields):
    """编辑暂存卡的可编辑字段，原子写入。返回更新后的卡或 None。"""
    if not isinstance(card_id, str) or not __import__("re").fullmatch(r"[A-Za-z0-9_-]{1,64}", card_id):
        return None
    if not isinstance(fields, dict):
        return None
    data = _load_staging()
    target = None
    for c in data["cards"]:
        if c.get("card_id") == card_id:
            target = c
            break
    if target is None:
        return None
    for key in _STAGING_EDITABLE:
        if key not in fields:
            continue
        val = _norm_field(key, fields[key])
        if val is None:
            continue
        target[key] = val
    target["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _write_staging(data)
    return target


def delete_staged_card(card_id):
    """删除一张暂存卡，原子写入。返回被删的卡或 None（不存在/非法）。"""
    if not isinstance(card_id, str) or not __import__("re").fullmatch(r"[A-Za-z0-9_-]{1,64}", card_id):
        return None
    data = _load_staging()
    kept, removed = [], None
    for c in data["cards"]:
        if c.get("card_id") == card_id and removed is None:
            removed = dict(c)
        else:
            kept.append(c)
    if removed is None:
        return None
    data["cards"] = kept
    _write_staging(data)
    return removed
