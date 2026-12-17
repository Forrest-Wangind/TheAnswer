# -*- coding: utf-8 -*-
"""冷启动卡片生成器：由 AI 结合「预设资料 + 简单问题」生成讲法候选卡。

用户 2026-12-15 需求（两轮反馈的累积）：
- 前期冷启动默认没有卡片 → 用 AI 现场生成对应卡片；
- 达到某置信度可默认采纳，否则展示前 5 条让用户选择；
- 卡片必须关联预设资料和问题（关联在 card_store.add_card 完成）。
- 反馈1：讲法不能受【使用者/长辈】口吻影响，完全以受众孩子为准。
- 反馈2（本轮核心）：不能按【人物形象】套卡片（如"玩具城堡里戴金冠的小人儿"
  这种没出处的空泛形象），而要按孩子的【知识水平】——先评估这个水平的孩子
  已经了解/感兴趣的具体事物（如"幼儿园小朋友熟悉《狮子王》"），从中挑一个
  有名字、有出处的具体锚点做类比；性别可作为初始兴趣倾向参考。

生成环节复用 backends.chat_completion（真实 DeepSeek）；测试用 MockCardGenerator，
确定性、不消耗 token。AI 返回非严格 JSON 时做容错解析并显式告警，不静默失败。
"""
import json
import re
import uuid
from . import backends

CARD_FIELDS_NOTE = """{
  "word": "英文单词或概念本身，如 king",
  "word_zh": "中文解释，如 国王",
  "domain": "领域：英语/语文/数学/通用",
  "hook_type": "钩子类型：类比映射/生活场景/对比反义/故事悬念",
  "anchor": "类比锚点：一个这个知识水平的孩子真正熟悉的通用事物，必须具体可观察，如『草原上的狮子（百兽之王）』『大象』『小兔子』『公主』『恐龙』『去动物园看狮子』。严格禁止：①任何动画/电影/游戏/绘本的具体角色名或作品名（如狮子王、木法沙、辛巴、艾莎、蜘蛛侠、奥特曼、小猪佩奇等，涉及版权）；②『一个小人儿』『某个小朋友』这类空泛形象。用通用类别词代替具体IP",
  "anchor_reason": "为什么判断这个知识水平的孩子熟悉这个锚点（结合年龄段/学段/性别倾向）",
  "hook_one_liner": "一句话钩子：把抽象概念挂到上面的 anchor 上那句具体的话",
  "hook_explain": "为什么这个钩子适合这个知识段的孩子",
  "sentence_pattern": "一句可跟读的短句（英文词给英文例句，中文概念给中文例句）",
  "prior_knowledge": ["孩子需要先具备的认知1", "认知2"],
  "story_scene": "一句画面描述，可用于生成视频/图片。若概念是抽象的身份/地位/等级/比较（如『王』『国王』『最厉害』『第一名』），画面里必须出现看得见的标志物或动作（如『狮子戴金王冠、小动物低头行礼』『冠军高举奖杯』），不能只用『站在高处/大家围着它』这类站位暗示——那样多模态视频里孩子仍然看不懂",
  "close_up_shot": "特写镜头：一句话描述【重点事物】的特写——画面里最能一眼体现这个概念的那件标志物/关键动作，只写特写镜头里看到的这一件东西及其细节（如『狮子头顶那顶镶宝石的金王冠特写：三只尖角，狮子一低头王冠轻轻晃动』『冠军高举过头顶的金色奖杯特写：杯身刻着一个大大的1』『跷跷板中间那个红色圆形支点特写』『被咬开一口的红苹果特写：果肉白白的、露出小黑籽』）。不要重复整幅画面，不要写背景和其他角色；每张卡都必须给，不能为空",
  "teaching_beats": ["教学节拍1", "节拍2", "节拍3"],
  "age_band": ["适用的年龄段，如 5-6"],
  "confidence": 0.0到1.0之间的数字，表示这张卡对当前孩子和问题的适配把握,
  "gen_params": {"asset_type": "视频", "style": "3D卡通", "duration_sec": 12, "ratio": "16:9"}
}"""


# 抽象身份/地位/等级/比较概念 → 画面里必须有"看得见的标志物或动作"，否则孩子难理解。
# 源自用户对卡片 g624a6f95 的反馈："狮子是百兽之王"却只写"站在高处、小动物围观"，
# 缺少"狮子戴王冠、动物行礼"这类具象动作，多模态视频里孩子依然看不懂。
_ABSTRACT_TITLE_RE = re.compile(
    r"王|king|queen|皇帝|公主|王子|冠军|第一|最厉害|最强|老大|英雄|首领|统治|霸主",
    re.I,
)
_VISUAL_MARKER_RE = re.compile(
    r"王冠|皇冠|金冠|冠冕|王座|宝座|皇座|披风|斗篷|权杖|戴|戴上|加冕|登基|"
    r"行礼|鞠躬|跪|俯首|臣服|敬礼|围拢|仰望|奖杯|奖牌|金牌|高举|举起|欢呼|坐上|挥舞",
    re.I,
)


def check_visual_marker(card):
    """抽象称号概念缺"看得见的标志物/动作"时返回告警文案，否则 None。

    只做提示性告警、不改写卡片：生成提示词已在源头强调"抽象概念可视化铁律"，
    这里兜底提醒人工复核（不静默放行）。
    """
    concept_fields = ("word", "word_zh", "hook_one_liner", "hook_explain", "sentence_pattern")
    concept_text = " ".join(str(card.get(f, "") or "") for f in concept_fields)
    if not _ABSTRACT_TITLE_RE.search(concept_text):
        return None
    visual_text = " ".join(str(card.get(f, "") or "") for f in ("story_scene", "close_up_shot", "hook_one_liner"))
    visual_text += " " + " ".join(str(b) for b in (card.get("teaching_beats") or []))
    if _VISUAL_MARKER_RE.search(visual_text):
        return None
    return ("抽象称号/等级概念缺少可视化标志物或动作（如『王冠+动物行礼』『奖杯+高举』），"
            "多模态画面里孩子可能难以理解")


def build_messages(enriched, question, detected=None, top_n=5):
    """构造生成卡片的 system/user 消息。

    两阶段原则（用户 2026-12-15 反馈）：
    1) 先按【知识水平】评估孩子已了解/感兴趣的具体事物（有名字、有出处）；
    2) 再从这些具体事物里挑 anchor 做类比，禁止空泛人物形象。
    使用者（长辈）不参与讲法；性别只作软性兴趣倾向参考，不写死类比。
    """
    det = detected or {}
    audience = (enriched or {}).get("audience") or {}
    # 注意：刻意不读取 speaker。使用者的画像只用于理解"简单表达"，不影响卡片讲法。
    gender = audience.get("gender") or ""
    interest_hint = audience.get("interest_hint") or ""

    system = (
        "你是儿童教育专家，擅长把抽象概念变成孩子能懂的具体讲法。\n"
        "请严格按下面两步来做，然后把结果输出为一个 JSON 对象：\n"
        "【第一步·知识水平评估】先根据孩子的年龄段/学段，评估这个水平的孩子"
        "已经了解或感兴趣的【通用事物】。要具体到可观察、能举例，例如："
        "动物（草原上的狮子、大象、长颈鹿、小兔子）、常见角色类别（国王、公主、恐龙、超人)、"
        "真实生活经历（去动物园看狮子、坐公交、过生日）。"
        "例如：5-6 岁孩子大多知道『狮子是草原上最厉害的动物』，也见过动物园里的狮子。"
        "把你的评估写进顶层 assessment 字段（一两句话）。\n"
        "【版权红线·非常重要】评估与卡片里一律使用【通用类别词】，"
        "严格禁止出现任何具体的动画/电影/游戏/绘本的角色名或作品名——"
        "包括但不限于：狮子王、木法沙、辛巴、冰雪奇缘、艾莎、安娜、蜘蛛侠、奥特曼、"
        "汪汪队、小猪佩奇、米老鼠、超级马里奥、哈利波特。这些涉及版权，必须避开。"
        "要说『狮子』而不是『木法沙/狮子王』，说『公主』而不是『艾莎』，"
        "说『会飞的超级英雄』而不是『蜘蛛侠』。\n"
        "【第二步·挑锚点做类比】从第一步评估出的通用事物里，为每张卡挑一个作为 anchor，"
        "把要讲的概念挂到它上面。anchor 必须具体、可观察，但只能是通用类别词；"
        "严格禁止写『一个小人儿』『某个小朋友』『城堡里的卡通小人』这类空泛人物形象，"
        "也禁止任何具体 IP 角色名。\n"
        "【抽象概念可视化铁律·非常重要】孩子是具体形象思维，抽象的身份/地位/等级/比较概念"
        "（如『王/国王/king』『最厉害/最强』『第一名/冠军』『英雄』）光靠旁白解释或站位暗示"
        "（如『狮子站在高处、大家围着它』）孩子依然看不懂。story_scene 画面和 teaching_beats 里"
        "必须给出【看得见的标志物或动作】：讲『百兽之王』要让狮子【戴上一顶金王冠】、让小动物"
        "【低头行礼/围拢仰望】；讲『国王』要画出【王冠+王座+披风】；讲『冠军』要画出【奖杯+高举动作】。"
        "凡是称号类概念，画面里必须出现能一眼认出『这就是王/冠军』的具体物件或动作，"
        "禁止只用抽象站位或空话。\n"
        "【特写镜头字段·非常重要】每张卡还必须单独给出 close_up_shot（特写镜头）字段："
        "用一句话写清【这个重点事物的特写】，也就是上面 story_scene 里最能一眼体现概念的那件标志物"
        "或关键动作（如『金王冠特写』『高举的奖杯特写』『跷跷板中间的红色支点特写』）。"
        "只聚焦这一件重点事物本身的外观/细节，不重复整幅画面、不写背景和陪衬角色；"
        "所有概念（不只是称号类）都必须填，不能留空。\n"
        "【兴趣倾向·软参考】" + (interest_hint or "性别未指定，不做兴趣倾向假设，请完全按知识水平评估。")
        + "这只是初始参考，不得刻板化；若不确定，给低置信度，交给父母选择。\n"
        "【严格禁止长辈类比】不要提及提问的长辈或使用者（如爷爷、奶奶、爸爸、妈妈），"
        "不要用长辈的身份、职业或口吻做类比（例如不要写『就像爷爷是家里的头儿一样』），"
        "不要把长辈写进句子、画面或教学节拍。\n"
        "【输出格式】只输出一个 JSON 对象，不要解释文字、不要 markdown 代码块：\n"
        '{"assessment": "你对这个知识水平孩子熟悉事物的评估（一两句）", "cards": ['
        + CARD_FIELDS_NOTE + "]}（数组里给出 " + str(top_n)
        + " 张不同的卡片，各用不同的 anchor 或不同角度；confidence 体现你对"
        "『这张卡的 anchor 确实为孩子熟悉、且适合讲这个概念』的真实把握，"
        "不确定就给低分，不要一律高分。）"
    )
    user = (
        f"受众（孩子）画像：年龄约 {audience.get('age_years', '?')} 岁，年龄段 {audience.get('age_band', '?')}，"
        f"学段 {audience.get('stage', '?')}，身份 {audience.get('role', '孩子')}，性别 {gender or '未指定'}\n"
        f"领域：{(enriched or {}).get('domain', '通用')}\n"
        f"原问题：{question}\n"
        f"已识别的目标概念：{det.get('target_word') or det.get('target_text') or '（未识别，请你判断）'}\n"
        f"意图类型：{det.get('intent_type', '讲解')}\n"
        "请先用第一步评估这个知识水平的孩子熟悉的具体事物，再据此生成候选卡片。"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


# 版权净化：AI 若违规输出具体 IP 角色/作品名，统一替换为通用类别词。
# 顺序：长的/具体的在前，避免短词先替换破坏长词。每条 (正则, 通用替代)。
_IP_REPLACEMENTS = [
    # 带作品名+连接的长形式优先，避免替换后残留"里的/的"或二次替换出重复括号
    (r"(?:《?狮子王》?(?:里的|中的|的))?木法沙[（(]?Mufasa[）)]?|木法沙|Mufasa", "草原上的狮子"),
    (r"(?:《?狮子王》?(?:里的|中的|的))?辛巴|Simba", "小狮子"),
    (r"《?狮子王》?", "狮子这种动物"),
    (r"(?:《?冰雪奇缘》?(?:里的|中的|的))?艾莎|Elsa", "公主"),
    (r"(?:《?冰雪奇缘》?(?:里的|中的|的))?安娜公主|安娜|Anna", "公主"),
    (r"《?冰雪奇缘》?", ""),
    (r"蜘蛛侠|Spider-?Man", "会飞的超级英雄"),
    (r"奥特曼|Ultraman", "巨人英雄"),
    (r"汪汪队|PAW Patrol", "小狗们"),
    (r"小猪佩奇|佩奇|Peppa Pig", "小猪"),
    (r"米老鼠|米奇|Mickey Mouse", "老鼠"),
    (r"超级马里奥|马里奥|Mario", "游戏里的管道工"),
    (r"哈利波特|Harry Potter", "魔法师"),
    (r"好饿的毛毛虫", "毛毛虫"),
    (r"猜猜我有多爱你", ""),
]


def sanitize_ip(text):
    """把文本里的具体 IP 角色/作品名替换为通用类别词，返回 (净化后文本, 命中列表)。

    这是版权兜底：即使 AI 违规输出了具体 IP，也在入库/展示前替换掉，不静默放过。
    """
    if not text:
        return text, []
    s = str(text)
    hits = []
    for pattern, repl in _IP_REPLACEMENTS:
        new, n = re.subn(pattern, repl, s, flags=re.IGNORECASE)
        if n > 0:
            hits.append(pattern)
            s = new
    # 清理替换后可能出现的重复括号（如"草原上的狮子（草原上的狮子）"→"草原上的狮子"）
    s = re.sub(r"([^\s（）]{2,12})（\1）", r"\1", s)
    # 清理空书名号、句首残留的"的"、多余空格
    s = re.sub(r"《\s*》", "", s)
    s = re.sub(r"^的", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s, hits


def parse_assessment(raw):
    """从 AI 原始返回里抽出顶层 assessment（知识水平评估），失败返回空串。"""
    if not raw:
        return ""
    text = str(raw).strip()
    m = re.search(r'"assessment"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    if not m:
        return ""
    try:
        return json.loads('"' + m.group(1) + '"')
    except Exception:
        return m.group(1).replace("\\n", " ")


def parse_cards(raw, top_n=5):
    """容错解析 AI 返回的 JSON：去 markdown 围栏、截取首个 JSON 对象、字段补全、置信度归一化。"""
    warnings = []
    if not raw or not str(raw).strip():
        return [], ["AI 返回空内容，未能生成卡片"]
    text = str(raw).strip()
    # 去掉可能的 ```json ... ``` 包裹
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    if fence:
        text = fence.group(1)
    # 截取第一个平衡的 JSON 对象
    start = text.find("{")
    if start == -1:
        return [], ["AI 返回内容里没有 JSON 对象"]
    depth, end = 0, -1
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end == -1:
        return [], ["AI 返回的 JSON 不完整（括号未闭合）"]
    try:
        data = json.loads(text[start:end])
    except Exception as e:
        return [], [f"AI 返回 JSON 解析失败：{str(e)[:80]}"]
    raw_cards = data.get("cards")
    if not isinstance(raw_cards, list) or not raw_cards:
        return [], ["AI 返回的 JSON 里没有 cards 数组"]

    cards = []
    for rc in raw_cards:
        if not isinstance(rc, dict):
            continue
        card = dict(rc)
        # 必填字段兜底
        card.setdefault("word", "")
        card.setdefault("word_zh", card["word"])
        card.setdefault("domain", "通用")
        card.setdefault("hook_type", "生活场景")
        card.setdefault("anchor", "")
        card.setdefault("anchor_reason", "")
        card.setdefault("hook_one_liner", "")
        card.setdefault("sentence_pattern", "")
        card.setdefault("prior_knowledge", [])
        card.setdefault("story_scene", "")
        card.setdefault("close_up_shot", "")
        card.setdefault("teaching_beats", [])
        card.setdefault("age_band", [])
        card.setdefault("gen_params", {})
        # 版权净化：对承载文本的所有字段兜底替换具体 IP 名，不静默放过
        ip_hits = []
        for fld in ("anchor", "anchor_reason", "hook_one_liner", "hook_explain",
                    "sentence_pattern", "story_scene", "close_up_shot"):
            cleaned, hits = sanitize_ip(card.get(fld, ""))
            card[fld] = cleaned
            ip_hits.extend(hits)
        card["teaching_beats"] = [sanitize_ip(b)[0] for b in (card.get("teaching_beats") or [])]
        card["prior_knowledge"] = [sanitize_ip(k)[0] for k in (card.get("prior_knowledge") or [])]
        if ip_hits:
            warnings.append(f"卡片含 {len(ip_hits)} 处具体 IP/版权词，已替换为通用类别词（版权红线）")
        card["card_id"] = f"g{uuid.uuid4().hex[:8]}"
        # 置信度归一化
        try:
            conf = float(card.get("confidence", 0.5))
        except (TypeError, ValueError):
            conf = 0.5
            warnings.append("某张卡的 confidence 非数字，已按 0.5 处理")
        card["confidence"] = max(0.0, min(1.0, conf))
        # 锚点质量告警：空泛人物形象直接告警，不静默放行
        anchor = str(card.get("anchor", ""))
        if not anchor:
            warnings.append("某张卡缺少 anchor（具体熟悉事物锚点），具象化质量可能较低")
        elif re.search(r"小人儿|某个小朋友|一个小朋友|城堡里.*小人|卡通小人", anchor):
            warnings.append(f"某张卡的 anchor『{anchor[:20]}』是空泛人物形象，不符合知识水平评估要求")
        if not card["hook_one_liner"]:
            warnings.append("某张卡缺少 hook_one_liner（一句话钩子），具象化质量可能较低")
        if not str(card.get("close_up_shot") or "").strip():
            warnings.append(
                f"卡片『{card.get('word_zh') or card.get('word')}』缺少 close_up_shot（特写镜头描述），"
                "将回退为泛化的镜头重点提示，无法点名具体标志物")
        vis_warn = check_visual_marker(card)
        if vis_warn:
            warnings.append(f"卡片『{card.get('word_zh') or card.get('word')}』：" + vis_warn)
        cards.append(card)
    cards.sort(key=lambda c: c["confidence"], reverse=True)
    return cards[:top_n], warnings


def decide(cards, threshold=None):
    """置信度分流：最高分 >= threshold → 自动采纳；否则返回 top_n 让用户选。

    返回 {"mode": "auto"|"select", "card":..., "candidates":[...], "threshold":...}
    """
    cfg = backends.load_config()
    thr = threshold if threshold is not None else cfg.get("card_confidence_threshold", 0.85)
    top_n = int(cfg.get("card_top_n", 5))
    if not cards:
        return {"mode": "none", "card": None, "candidates": [], "threshold": thr}
    best = cards[0]
    if best.get("confidence", 0) >= thr:
        return {"mode": "auto", "card": best, "candidates": [best], "threshold": thr}
    return {"mode": "select", "card": None, "candidates": cards[:top_n], "threshold": thr}


class AICardGenerator:
    """真实 AI 生成器（DeepSeek / OpenAI 兼容）。未配 token 时抛 RuntimeError。"""

    def generate(self, enriched, question, detected=None, top_n=None):
        cfg = backends.load_config()
        n = int(top_n or cfg.get("card_top_n", 5))
        messages = build_messages(enriched, question, detected, top_n=n)
        raw = backends.chat_completion(
            cfg, messages,
            temperature=cfg.get("card_gen_temperature", 0.3),
        )
        cards, warnings = parse_cards(raw, top_n=n)
        decision = decide(cards)
        assessment_raw = parse_assessment(raw)
        assessment, ip_hits = sanitize_ip(assessment_raw)
        if ip_hits:
            warnings.append("知识水平评估里含具体 IP 名，已替换为通用类别词（版权红线）")
        return {
            "cards": cards, "decision": decision, "raw": raw, "warnings": warnings,
            "assessment": assessment, "source": "ai",
        }


class MockCardGenerator:
    """测试夹具：确定性生成候选卡，不消耗 token、不依赖网络。

    用于测试「置信度分流 / 关联入库 / 检索复用」逻辑，不代表真实生成质量。
    """

    def __init__(self, high_confidence=False):
        self.high_confidence = high_confidence

    def generate(self, enriched, question, detected=None, top_n=None):
        cfg = backends.load_config()
        n = int(top_n or cfg.get("card_top_n", 5))
        det = detected or {}
        word = det.get("target_word") or det.get("target_text") or "国王"
        domain = (enriched or {}).get("domain") or "通用"
        age_band = ((enriched or {}).get("audience") or {}).get("age_band") or "5-6"
        base_conf = 0.92 if self.high_confidence else 0.62
        cards = []
        templates = [
            ("类比映射", "孩子熟悉的具体事物做类比", "先记住一句具体的话，再用孩子熟悉的东西打比方。"),
            ("生活场景", "日常生活里的真实情境", "把概念放进孩子每天见到的场景里讲。"),
            ("对比反义", "用相反/对比的事物锚定", "用好和坏、大和小这样成对的东西帮助理解。"),
            ("故事悬念", "用一个短故事引出概念", "讲一个孩子爱听的小故事，把概念藏在故事里。"),
            ("动作模仿", "用可以做的动作帮助记忆", "让孩子做一个动作，边做边说，加深印象。"),
        ]
        for i, (hook_type, explain, hook) in enumerate(templates[:n]):
            conf = max(0.05, round(base_conf - i * 0.07, 2))
            cards.append({
                "card_id": f"mock{i+1}",
                "word": word,
                "word_zh": word,
                "domain": domain,
                "hook_type": hook_type,
                "anchor": "【测试锚点】草原上的狮子",
                "anchor_reason": "【测试】该年龄段孩子普遍知道狮子是草原上的大王",
                "hook_one_liner": f"【测试卡】用{hook_type}讲『{word}』：{hook}",
                "hook_explain": explain,
                "sentence_pattern": f"这是一句关于{word}的测试短句。",
                "prior_knowledge": ["孩子的基础认知"],
                "story_scene": f"关于{word}的测试画面。",
                "close_up_shot": f"【测试】关于{word}的标志物特写镜头。",
                "teaching_beats": ["领读", "举例", "互动"],
                "age_band": [age_band],
                "confidence": conf,
                "gen_params": {"asset_type": "视频", "style": "3D卡通", "duration_sec": 12, "ratio": "16:9"},
            })
        decision = decide(cards)
        return {
            "cards": cards, "decision": decision, "raw": "", "warnings": [],
            "assessment": "【测试】该知识水平孩子熟悉狮子、大象等草原动物", "source": "mock",
        }


def get_generator(cfg=None, force_mock=False, mock_high_confidence=False):
    """选择生成器。force_mock 用于测试；否则用真实 AI。"""
    if force_mock:
        return MockCardGenerator(high_confidence=mock_high_confidence)
    return AICardGenerator()
