# -*- coding: utf-8 -*-
"""内置 AI 后端。

默认：DeepSeek（真实 AI，OpenAI 兼容接口），通过 data/config.json 的 api_key
     或环境变量 DEEPSEEK_API_KEY 提供 token。token 不写死在代码里。
可选：openai（OpenAI 兼容）、mock（离线降级，需显式配置 backend="mock"）。

两类用途：
1. 生成答案：XxxBackend.generate(intent, question, enriched)
2. 生成讲法卡：chat_completion(cfg, messages) —— 冷启动时由 AI 结合画像+问题生成候选卡

不静默失败：未配置 token 时明确抛错，由上层转成 kind=unreachable。
"""
import json
import os
import re
import urllib.request
import urllib.error
from pathlib import Path

_DATA = Path(__file__).resolve().parent.parent / "data"
CONFIG_PATH = _DATA / "config.json"

DEFAULT_CONFIG = {
    "backend": "deepseek",
    "api_key": "",                              # 在此填写 DeepSeek token（优先于环境变量）
    "api_key_env": "DEEPSEEK_API_KEY",          # 或设置该环境变量
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",                   # deepseek-chat / deepseek-reasoner
    "temperature": 0.4,
    "timeout": 60,
    # 卡片生成参数（新需求：冷启动 AI 生成候选卡 + 置信度分流）
    "card_confidence_threshold": 0.85,          # >= 该阈值自动采纳最高卡，否则展示 top_n 条让用户选
    "card_top_n": 5,                            # 低置信度时展示的候选卡数量
    "card_gen_temperature": 0.3,                # 生成卡片的温度（偏低，求稳定）
    # 保留旧字段以兼容历史配置
    "openai_base_url": "https://api.openai.com/v1",
    "openai_model": "gpt-4o-mini",
    "openai_api_key_env": "OPENAI_API_KEY",
}

_MASK = "****"


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def _mask_key(key):
    if not key:
        return ""
    if len(key) <= 8:
        return _MASK
    return f"{key[:4]}{_MASK}{key[-4:]}"


def public_config():
    """对外展示用：api_key 脱敏，避免泄露。

    注意顺序：必须先用原始 token 判断 configured，再脱敏覆盖 api_key，
    否则掩码里的 **** 会让 resolve_api_key 误判为未配置（health 误报）。
    """
    cfg = dict(load_config())
    cfg["token_configured"] = bool(resolve_api_key(cfg))
    cfg["api_key"] = _mask_key(cfg.get("api_key", ""))
    return cfg


def save_config(cfg):
    """保存配置；若 api_key 是掩码占位符则保留原值（防止脱敏值覆盖真实 token）。"""
    merged = load_config()
    incoming = dict(cfg or {})
    key = incoming.get("api_key")
    if key and _MASK in key:
        incoming["api_key"] = merged.get("api_key", "")
    merged.update(incoming)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged


def resolve_api_key(cfg):
    """token 优先级：config.json 的 api_key > 环境变量。"""
    key = (cfg or {}).get("api_key") or ""
    if key and _MASK not in key:
        return key
    env = (cfg or {}).get("api_key_env") or "DEEPSEEK_API_KEY"
    return os.environ.get(env, "")


def _backend_spec(cfg):
    """解析出当前后端的 base/model/key/name。backend=mock 返回 None。"""
    cfg = cfg or load_config()
    b = (cfg.get("backend") or "deepseek").lower()
    if b == "mock":
        return None
    if b == "openai":
        key = os.environ.get(cfg.get("openai_api_key_env", "OPENAI_API_KEY"), "") or resolve_api_key(cfg)
        return {
            "base": cfg.get("openai_base_url") or "https://api.openai.com/v1",
            "model": cfg.get("openai_model") or "gpt-4o-mini",
            "key": key, "name": "openai",
        }
    return {
        "base": cfg.get("base_url") or "https://api.deepseek.com/v1",
        "model": cfg.get("model") or "deepseek-chat",
        "key": resolve_api_key(cfg), "name": "deepseek",
    }


def _http_chat(spec, messages, temperature=0.4, timeout=60):
    """底层 OpenAI 兼容 chat 调用，返回 message.content 字符串。"""
    if not spec or not spec.get("key"):
        name = (spec or {}).get("name", "AI")
        raise RuntimeError(
            f"未配置 [{name}] 的 API token。请在 data/config.json 填写 api_key，"
            f"或设置环境变量 DEEPSEEK_API_KEY。"
        )
    payload = json.dumps({
        "model": spec["model"],
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{spec['base'].rstrip('/')}/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {spec['key']}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        if e.code == 401:
            raise RuntimeError(f"DeepSeek token 无效或过期（401）：{detail}")
        if e.code == 429:
            raise RuntimeError(f"请求过于频繁或余额不足（429）：{detail}")
        raise RuntimeError(f"AI 服务返回 HTTP {e.code}：{detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 AI 服务（{spec['base']}）：{e.reason}")
    try:
        return body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"AI 返回格式异常：{str(body)[:300]}")


def chat_completion(cfg=None, messages=None, temperature=None):
    """通用 AI 文本调用（卡片生成用）。返回字符串。未配 token 时抛 RuntimeError。"""
    cfg = cfg or load_config()
    spec = _backend_spec(cfg)
    temp = cfg.get("card_gen_temperature", 0.3) if temperature is None else temperature
    return _http_chat(spec, messages or [], temperature=temp, timeout=cfg.get("timeout", 60))


# ---------------------------------------------------------------- 答案讲解语言模式
# 用户 2026-12-16 需求：画像里可设置「答案讲解语言」——
#   bilingual（默认，中英结合）：长辈/父母也能看懂，便于应用使用者理解；
#   english（全英语）：整段讲解只用简单英语，利于孩子提高英语。
# 两套 prompt 都保留：受众中心、版权红线、禁空泛形象、禁长辈口吻、用 anchor 锚点。
_ANSWER_BASE = (
    "你是一位面向儿童的耐心老师。根据给定的『具象化意图』，生成一段讲解答案："
    "先给一句孩子能跟读的短句，再用一个孩子熟悉的具体例子解释，最后给3条教学/互动节拍。"
    "语言简单、具体、口语化，不要出现抽象术语。"
    "讲解完全以受众孩子的【知识水平】为准：必须用具体可观察的通用事物举例"
    "（如『草原上的狮子是百兽之王』『大象的长鼻子』『去动物园看狮子』），"
    "也就是具象化意图里给出的 anchor 锚点；"
    "【版权红线】一律用通用类别词，严格禁止出现任何具体动画/电影/游戏/绘本的角色名或作品名"
    "（如狮子王、木法沙、辛巴、艾莎、蜘蛛侠、奥特曼、小猪佩奇等），说『狮子』不要说『木法沙』。"
    "严格禁止用『一个小人儿』『城堡里的卡通小人』这类空泛人物形象，那不算贴切。"
    "不要提及提问的长辈（如爷爷、奶奶），不要用长辈的身份或口吻做类比"
    "（例如不要写『就像爷爷是家里的头儿一样』），即便具象化意图里出现这类内容也要改写掉。"
    "讲解对象请当作具体的人（如『6岁的女孩』），不要称『受众』。"
)

_ANSWER_LANG_RULES = {
    "bilingual": (
        "【讲解语言·中英结合】默认模式：讲解以中文为主，英文词/句给出并附简单中文对照，"
        "让应用使用者（孩子的父母/长辈）也能读懂、便于理解和辅导；"
        "关键英文短句要清晰标出，方便孩子跟读。"
    ),
    "english": (
        "【讲解语言·全英语】整段答案【只用英语】讲解，不要出现任何中文。"
        "句子要短、用词要简单，严格贴合受众孩子的年龄与知识水平（如『The lion is the king.』）；"
        "先给一句孩子能跟读的英文短句，再用 anchor 锚点举例，最后给3条英文教学/互动节拍。"
        "这是为了帮助孩子提高英语，但仍必须具体、可理解，不要用超出其水平的复杂词。"
        "切记：本模式下全程不得出现中文（包括旁白、字幕、画面文字、括号注释），一个汉字都不允许。"
    ),
}


def build_answer_system(enriched=None):
    """按画像的 answer_language 返回答案讲解的 system prompt（可单测，不依赖网络）。"""
    lang = (enriched or {}).get("answer_language", "bilingual")
    if lang not in _ANSWER_LANG_RULES:
        lang = "bilingual"
    return _ANSWER_BASE + "\n" + _ANSWER_LANG_RULES[lang]


def build_answer_messages(intent, question="", enriched=None):
    """构造答案生成的 messages（system + user），语言模式由 enriched.answer_language 决定。"""
    system = build_answer_system(enriched)
    lang = (enriched or {}).get("answer_language", "bilingual")
    lang_label = "全英语讲解" if lang == "english" else "中英结合讲解"
    audience = json.dumps((enriched or {}).get("audience", {}), ensure_ascii=False)
    user = (
        f"讲解对象（请当作具体的人，如『6岁的女孩』，不要称『受众』）：{audience}\n"
        f"领域：{(enriched or {}).get('domain', '')}\n"
        f"讲解语言模式：{lang_label}（务必严格遵守 system 里的讲解语言要求）\n"
        f"用户原问题：{question}\n"
        f"具象化意图：{intent.get('concretized')}\n"
        f"改动说明：{json.dumps(intent.get('changes', []), ensure_ascii=False)}\n"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ---------------------------------------------------------------- 全英文交付提示词（给下游视频/图片 AI）
# 用户 2026-12-16 反馈：全英文模式下，把「具象化意图」贴给外部 AI 生成视频，旁白里仍有中文。
# 根因：具象化意图本身是用中文模板 + 中文卡片字段拼出来的，且不带任何语言约束，
#      下游 AI 看到中文就顺着用中文讲解。答案 prompt 只能管住内置答案，管不住外传的意图。
# 方案：全英文模式下把意图改写成「纯英文交付提示词」——显式语言锁放开头与结尾、
#      全英文结构（Audience/Goal/Anchor/Key sentence/Visual scene/Narration script）、
#      卡片中文内容要求先译成简单英文；并做汉字检测，命中则纠错重试一次，
#      仍不合格回退确定性全英文模板，保证外传给下游的文字零中文。
_CJK_PATTERN = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")


def contains_cjk(text):
    """是否包含汉字或中文/全角标点（用于校验交付提示词是否纯英文）。"""
    return bool(_CJK_PATTERN.search(text or ""))


_DELIVERY_EN_RULE = (
    "LANGUAGE RULE (highest priority): The ENTIRE output must be in English ONLY. "
    "Do NOT write a single Chinese character or Chinese punctuation anywhere — "
    "no Chinese notes, no Chinese translations, no Chinese in brackets. "
    "If the input contains Chinese, translate it into short simple English first. "
    "Any Chinese character in the output makes the output INVALID."
)

_DELIVERY_EN_SYSTEM = (
    "You are a prompt engineer for children's educational video generation. "
    "Rewrite the given teaching brief into ONE clean, ready-to-paste production prompt "
    "for an external text-to-video AI.\n"
    + _DELIVERY_EN_RULE + "\n"
    "Rules:\n"
    "1. Keep every pedagogical decision in the brief: audience, target concept, the familiar anchor, "
    "the exact key sentence, visual scene, and the teaching beats. Do not invent new concepts.\n"
    "2. Do NOT mention grandparents, parents, or any adult speaker; write only for the child audience.\n"
    "3. No copyrighted characters, brands, movie or book titles. Use generic animals/objects "
    "(say 'a lion', not 'Mufasa' or 'The Lion King').\n"
    "4. CONCRETE VISUAL MARKERS: the Visual scene MUST show a visible, concrete object or action that "
    "a young child can SEE and that carries the concept — e.g. a golden CROWN for a king, a raised trophy "
    "for a champion, a marked FULCRUM on a seesaw for a lever. NEVER express the concept only through an "
    "abstract pose or words ('standing high', 'others looking up'). Carry over every such marker from the "
    "brief; if the brief's Visual scene lacks one, pick a fitting concrete object or action yourself.\n"
    "5. CLOSE-UP SHOT IN THE VISUAL SCENE (for literal/execution-driven video models such as SeeDance): "
    "the brief carries an explicit CLOSE-UP SHOT description — the 镜头重点（特写镜头） clause and the "
    "'Close-up shot field' line, which names the single key object/action and its close-up detail. "
    "Translate THAT description into short simple English and WRITE IT INTO your Visual scene as an explicit "
    "CLOSE-UP SHOT that is a clear FOCAL POINT — keep the exact object and detail the brief gives. "
    "Only if the brief has no close-up description at all: look at the Visual scene, identify the concrete "
    "object or action there that best carries the concept (a crown on the head, a raised trophy, a "
    "marked fulcrum on the seesaw, etc.) from the brief's own scene, and write that as the CLOSE-UP SHOT — "
    "do not copy any fixed word list. Keep it brief and natural; no need to specify camera distance, glow, "
    "shine, or how dominant it must look — leave the exact styling to the video model. The point is simply "
    "that the marker reads clearly rather than getting lost in a crowded wide shot.\n"
    "6. Output plain text only, no markdown fences, no commentary. Use EXACTLY this structure:\n"
    "Language rule: ALL voice-over, narration, captions and on-screen text MUST be English only. Never speak or display Chinese.\n"
    "Audience: <e.g. a 5-year-old girl>\n"
    "Goal: <what the child should understand, with the target concept>\n"
    "Anchor: <the familiar everyday thing used as analogy>\n"
    "Key sentence to read aloud: \"<the exact sentence>\"\n"
    "Visual scene: <one concrete visual description>\n"
    "Narration script (English only, short simple sentences):\n"
    "1. <sentence>\n2. <sentence>\n3. <sentence>\n"
    "On-screen captions (English only): <2-4 short words>\n"
    "Hard constraints: English-only narration and captions; zero Chinese characters; no copyrighted characters; "
    "no adult or grandparent voice; keep sentences very short for a young child; under 130 words total; "
    "the visual scene MUST include a concrete object or action that carries the concept — never just an abstract "
    "pose or words; give that marker a CLOSE-UP SHOT and make it a clear FOCAL POINT, without prescribing "
    "special glow or camera distance.\n"
    "ALL spoken and on-screen text is English only."
)


def build_delivery_messages(intent, question="", enriched=None):
    """构造『纯英文交付提示词』的改写 messages（可单测，不依赖网络）。"""
    enriched = enriched or {}
    aud = enriched.get("audience") or {}
    card = intent.get("card") or {}
    user = (
        f"Audience (child) profile: {json.dumps(aud, ensure_ascii=False)}\n"
        f"Child age: {aud.get('age_years', '?')} years old; age band: {aud.get('age_band', '?')}\n"
        f"Original question: {question}\n"
        f"Target concept (English word if any): {card.get('word') or (intent.get('detected') or {}).get('target_word') or ''}\n"
        f"Teaching brief (may contain Chinese; translate ALL of it into simple English):\n"
        f"{intent.get('concretized')}\n"
        f"Key sentence field (may be Chinese or English): {card.get('sentence_pattern') or ''}\n"
        f"Close-up shot field (may contain Chinese; translate it into simple English and use it verbatim "
        f"as the CLOSE-UP SHOT in your Visual scene): "
        f"{card.get('close_up_shot') or '(none given — derive the close-up from the Teaching brief visual scene)'}\n"
        "Rewrite the brief into the pure-English production prompt using the required structure. "
        "REMEMBER: zero Chinese characters in your output."
    )
    return [{"role": "system", "content": _DELIVERY_EN_SYSTEM}, {"role": "user", "content": user}]


def _strip_code_fence(text):
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?```$", "", t).strip()
    return t


def _ascii_only(text):
    """去掉汉字/中文标点，只保留可安全外传的非中文内容。"""
    return _CJK_PATTERN.sub("", str(text or "")).strip()


def english_delivery_fallback(intent, enriched=None):
    """确定性全英文兜底模板（不依赖网络，保证零中文）。"""
    enriched = enriched or {}
    card = intent.get("card") or {}
    aud = enriched.get("audience") or {}
    age = aud.get("age_years")
    gender = aud.get("gender")
    if gender in ("男", "女") and age:
        who = f"a {age}-year-old {'boy' if gender == '男' else 'girl'}"
    elif age:
        who = f"a {age}-year-old child"
    elif gender in ("男", "女"):
        who = "a boy" if gender == "男" else "a girl"
    else:
        who = "a young child"
    word = _ascii_only(card.get("word") or (intent.get("detected") or {}).get("target_word") or "") or "the concept"
    sentence = _ascii_only(card.get("sentence_pattern") or "")
    # 兜底画面：优先用卡片里 AI 生成的 close_up_shot（若本身已是英文，可直接点名重点事物）；
    # 否则无法从中文 brief 派生具体物件，统一给通用的特写焦点要求（仍零中文）。
    close_up = str(card.get("close_up_shot") or "").strip()
    if close_up and not contains_cjk(close_up):
        visual = (f"A CLOSE-UP SHOT of {close_up} as the FOCAL POINT of the scene; "
                  f"other characters and the background around it, kept simple and natural.")
    else:
        visual = (f"A CLOSE-UP SHOT showing a clear marker of \"{word}\" as the FOCAL POINT of the scene; "
                  f"other characters and the background around it, kept simple and natural.")
    lines = [
        "Language rule: ALL voice-over, narration, captions and on-screen text MUST be English only. Never speak or display Chinese.",
        f"Audience: {who}",
        f"Goal: help the child understand \"{word}\"",
        "Narration script (English only, short simple sentences):",
        f"1. Look! This is {word}.",
        f"2. {sentence or f'Say it with me: {word}.'}",
        "3. Now you try!",
        f"On-screen captions (English only): {word}",
        "Hard constraints: English-only narration and captions; zero Chinese characters; no copyrighted characters; "
        "no adult or grandparent voice; keep sentences very short for a young child; "
        "give the story's key marker a CLOSE-UP SHOT and make it a clear FOCAL POINT, "
        "without prescribing a special glow or camera distance, never just an abstract pose or a flat wide shot.",
        "ALL spoken and on-screen text is English only.",
    ]
    if sentence:
        lines.insert(4, f"Key sentence to read aloud: \"{sentence}\"")
    lines.insert(5 if sentence else 4, f"Visual scene: {visual}")
    text = "\n".join(lines)
    if contains_cjk(text):
        text = "Language rule: ALL voice-over, narration, captions and on-screen text MUST be English only. Never speak or display Chinese.\nALL spoken and on-screen text is English only."
    return text


def build_english_delivery_prompt(intent, question="", enriched=None, cfg=None):
    """全英文交付提示词：AI 改写 → 汉字检测 → 纠错重试 1 次 → 确定性英文兜底。

    不抛异常：AI 不可用或输出仍含中文时走兜底模板，并在 warning 里显式说明，不静默失败。
    返回 dict: {prompt, method(ai_rewrite|fallback_template), has_cjk, attempts, warning?}
    """
    cfg = cfg or load_config()
    msgs = build_delivery_messages(intent, question=question, enriched=enriched)
    attempts = 0
    last_text = ""
    for attempt in (1, 2):
        attempts = attempt
        try:
            raw = chat_completion(cfg, msgs, temperature=0.2)
        except Exception as e:
            return {
                "prompt": english_delivery_fallback(intent, enriched),
                "method": "fallback_template", "has_cjk": False, "attempts": attempts,
                "warning": f"全英文交付提示词改写失败（{e}），已用确定性全英文模板兜底。",
            }
        text = _strip_code_fence(raw).strip()
        last_text = text
        if text and not contains_cjk(text):
            return {"prompt": text, "method": "ai_rewrite", "has_cjk": False, "attempts": attempts}
        # 输出里还有中文 → 明确纠错后再试一次
        msgs = msgs + [
            {"role": "assistant", "content": text[:1500]},
            {"role": "user", "content": (
                "Your previous output contained Chinese characters, which is INVALID. "
                "Rewrite the whole prompt again completely in English. "
                "Zero Chinese characters and zero Chinese punctuation. "
                "Translate every Chinese phrase to short simple English first. "
                "Output only the final English prompt."
            )},
        ]
    return {
        "prompt": english_delivery_fallback(intent, enriched),
        "method": "fallback_template", "has_cjk": bool(contains_cjk(last_text)), "attempts": attempts,
        "warning": "AI 改写结果仍含中文，已回退到确定性全英文模板，保证交付给下游的是纯英文提示词。",
    }


class OpenAICompatibleBackend:
    """通用 OpenAI 兼容 chat 后端（DeepSeek / OpenAI 共用）。"""

    def __init__(self, cfg, spec, name="openai-compatible"):
        self.cfg = cfg
        self.spec = spec
        self.model = spec["model"]
        self.key = spec["key"]
        self.name = name
        if not self.key:
            raise RuntimeError(
                f"未配置 [{name}] 的 API token。请在 data/config.json 填写 api_key，"
                f"或设置环境变量 DEEPSEEK_API_KEY。"
            )

    def generate(self, intent, question="", enriched=None):
        if intent.get("skipped"):
            return "（这是寒暄/简单回应，未进入具象化流程，未调用 AI。）"
        messages = build_answer_messages(intent, question=question, enriched=enriched)
        return _http_chat(
            self.spec,
            messages,
            temperature=self.cfg.get("temperature", 0.4),
            timeout=self.cfg.get("timeout", 60),
        )


class DeepSeekBackend(OpenAICompatibleBackend):
    def __init__(self, cfg):
        super().__init__(cfg, _backend_spec(cfg), name="deepseek")


class OpenAIBackend(OpenAICompatibleBackend):
    def __init__(self, cfg):
        super().__init__(cfg, _backend_spec(cfg), name="openai")


class MockLLMBackend:
    """离线降级后端（需显式 backend=mock）。用具象化结果 + 关联卡片拼答案。"""

    name = "mock"

    def generate(self, intent, question="", enriched=None):
        card = intent.get("card") or {}
        if intent.get("skipped"):
            return "（这是寒暄/简单回应，未进入具象化流程。）"
        if card:
            beats = card.get("teaching_beats", [])
            return (
                f"【离线 Mock 答案】\n先记住这句话：{card.get('sentence_pattern', '')}\n"
                f"小窍门：{card.get('hook_one_liner', '')}\n"
                f"【怎么教】\n" + "\n".join(f"  {i+1}. {b}" for i, b in enumerate(beats))
            )
        return f"【离线 Mock 答案（兜底）】\n{intent.get('concretized', '')}"


def get_backend(cfg=None):
    cfg = cfg or load_config()
    b = (cfg.get("backend") or "deepseek").lower()
    if b == "mock":
        return MockLLMBackend()
    if b == "openai":
        return OpenAIBackend(cfg)
    return DeepSeekBackend(cfg)  # 默认 deepseek
