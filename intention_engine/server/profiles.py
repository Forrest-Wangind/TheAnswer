# -*- coding: utf-8 -*-
"""画像建模：把父母预设的原始字段，翻译成引擎可用的认知水平标签。

设计要点（对应分析报告）：
- 受众知识水平是"改写的驱动变量"，不是附加字段 → 这里算出 audience_age_band，
  直接决定种子库选哪张卡、用多简单的措辞。
- 年龄与班级冲突时以班级为准，并显式告警，绝不静默。
"""
from datetime import date
import re

# 班级/年级关键词 → 年龄段 label（与种子卡 age_band 对齐）
# 注意：匹配用「子串包含」，因此更具体/更高学段的条目必须排在前面。
# 否则「初中一年级」会先命中「一年级」被误判为 6-7（真实 bug，2026-12-15 测试暴露）。
_GRADE_BANDS = [
    (["初中", "七年级", "八年级", "九年级", "中学", "高中"], "13-15"),
    (["小班", "托班", "学前"], "3-4"),
    (["中班"], "4-5"),
    (["大班", "幼儿园"], "5-6"),
    (["一年级", "小学一年级", "1年级"], "6-7"),
    (["二年级", "2年级"], "7-8"),
    (["三年级", "四年级", "3年级", "4年级"], "9-10"),
    (["五年级", "六年级", "5年级", "6年级"], "11-12"),
]

# 性别 → 初始兴趣倾向（软性参考，不是硬规则；需结合知识水平，避免刻板化）
# 用户 2026-12-15 反馈：性别可能影响 AI 一开始选什么具体事物做锚点
# （如男孩偏英雄、女孩偏公主），但仅作初始参考，最终以孩子实际熟悉的事物为准。
_GENDER_INTEREST_HINT = {
    "男": "可优先考虑英雄、探险、恐龙、汽车、超能力等主题的具体角色/作品做类比锚点（仅供参考，勿刻板化）",
    "男童": "可优先考虑英雄、探险、恐龙、汽车、超能力等主题的具体角色/作品做类比锚点（仅供参考，勿刻板化）",
    "女孩": "可优先考虑公主、童话、小动物、家庭生活等主题的具体角色/作品做类比锚点（仅供参考，勿刻板化）",
    "女": "可优先考虑公主、童话、小动物、家庭生活等主题的具体角色/作品做类比锚点（仅供参考，勿刻板化）",
    "女童": "可优先考虑公主、童话、小动物、家庭生活等主题的具体角色/作品做类比锚点（仅供参考，勿刻板化）",
}


def interest_hint_from_gender(gender):
    """性别 → 软性兴趣倾向提示。未指定/未知返回中性提示，不臆断。"""
    if not gender:
        return "性别未指定：不做兴趣倾向假设，请完全按知识水平评估孩子熟悉的事物"
    g = str(gender).strip()
    if g in ("男", "男孩", "男童", "male", "M", "m"):
        return _GENDER_INTEREST_HINT["男"]
    if g in ("女", "女孩", "女童", "female", "F", "f"):
        return _GENDER_INTEREST_HINT["女"]
    return f"性别『{g}』未识别：不做兴趣倾向假设，请完全按知识水平评估孩子熟悉的事物"


# 学历 → 表达风格标签
_EDU_STYLE = {
    "小学": "口语化，常用具体名词，句子短",
    "初中": "口语为主，能理解简单因果",
    "高中": "可理解抽象词与举例",
    "本科": "可理解结构化说明与抽象概念",
    "本科以上": "可理解结构化说明与抽象概念",
    "大专": "可理解简单归纳",
}


def age_from_birth(birth_ym, today=None):
    """由 'YYYY-MM' 或 'YYYY-MM-DD' 计算周岁。无效返回 None。"""
    if not birth_ym:
        return None
    today = today or date.today()
    m = re.match(r"^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", str(birth_ym).strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
    try:
        born = date(y, mo, d)
    except ValueError:
        return None
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return age if 0 <= age <= 120 else None


def _band_from_age(age):
    if age is None:
        return None
    if age <= 3:
        return "3-4"
    if age <= 4:
        return "4-5"
    if age <= 6:
        return "5-6"
    if age <= 8:
        return "7-8"
    if age <= 10:
        return "9-10"
    if age <= 12:
        return "11-12"
    return "13-15"


def stage_from_grade(grade):
    """班级/年级文本 → (学段, 年龄段 label)。"""
    if not grade:
        return None, None
    g = str(grade)
    for keys, band in _GRADE_BANDS:
        if any(k in g for k in keys):
            stage = "学龄前" if band in ("3-4", "4-5", "5-6") else "小学" if band in ("6-7", "7-8", "9-10", "11-12") else "中学"
            return stage, band
    # 直接写了年龄段，如 "5-6"
    m = re.search(r"(\d)\s*[-~到]\s*(\d)\s*岁?", g)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return "学龄前" if b <= 6 else "小学", f"{a}-{b}"
    return None, None


def style_from_education(education):
    if not education:
        return "默认：口语化表达"
    for k, v in _EDU_STYLE.items():
        if k in str(education):
            return v
    return "默认：口语化表达"


def normalize_answer_language(val):
    """答案讲解语言模式（用户 2026-12-16 需求）。

    - bilingual：中英结合（默认）——便于应用使用者（长辈/父母）理解；
    - english：全英语讲解——对孩子提高英语更有帮助。

    兼容多种写法；非法/空值一律回退 bilingual，不静默产生第三种模式。
    """
    v = str(val or "").strip().lower()
    if v in ("en", "eng", "english", "english_only", "english-only", "全英语", "全英文", "英文", "纯英文", "英语"):
        return "english"
    return "bilingual"


# 非英语学科关键词：用于判断问题是否为英语类问题（全英语模式只对英语类问题生效）。
# 用户 2026-12-16 需求：中英结合/全英语按钮不应无差别作用于所有学科，
# 否则孩子「知识没懂、语言也不懂」。故加入学科门控，非英语学科自动回落中英结合。
_NON_ENGLISH_HINTS = {
    "数学": ["数学", "分数", "加减乘除", "算式", "等于", "面积", "几何", "方程", "代换", "小数", "百分比", "周长"],
    "语文": ["语文", "成语", "古诗", "修辞", "比喻", "汉字", "病句", "作文", "拼音"],
    "物理": ["物理", "杠杆", "速度", "浮力", "电压", "电流", "光的反射"],
    "化学": ["化学", "分子", "原子", "元素", "化学反应", "化合价"],
    "生物": ["生物", "细胞", "光合作用", "呼吸作用"],
    "历史": ["历史", "朝代", "古代", "战役", "朝代更替"],
    "地理": ["地理", "经纬度", "地形", "气候类型"],
    "科学": ["科学", "自然现象", "科学实验"],
}
_ENGLISH_TEXT_HINTS = ("英语", "英文", "english", "单词", "word", "用英语", "说英语")


def is_english_task(question, enriched=None, detected=None):
    """判定本题是否为英语类问题（决定全英语模式是否生效）。

    判定优先级：
    1) 问题文本出现英语学习信号（含"英语/英文/english/单词"等）→ 是；
    2) 问题文本命中非英语学科关键词（数学/语文/物理…）→ 否；
    3) 以上均无明确信号 → 回退画像 domain（画像专注英语教学时视作英语类）。

    这样避免"画像设了全英语、但问的是数学题"被错误地全英文讲解。
    """
    text = str(question or "").lower()
    d_text = (detected or {}).get("domain_from_text")
    if d_text == "英语" or any(h.lower() in text for h in _ENGLISH_TEXT_HINTS):
        return True, "英语"
    for subject, hints in _NON_ENGLISH_HINTS.items():
        if d_text == subject or any(h in text for h in hints):
            return False, subject
    domain = str((enriched or {}).get("domain") or "")
    if "英语" in domain or "english" in domain.lower():
        return True, "英语"
    return False, domain or "通用"


def effective_answer_language(enriched, question=None, detected=None):
    """综合画像设置与问题学科，返回本次实际生效的讲解语言与可读说明。

    返回 dict:
      configured      画像原始设置（english/bilingual）
      language        本次实际生效语言（english/bilingual）
      english_applied 全英语是否真正生效
      downgraded      是否因非英语学科而回落
      domain          判定出的学科
      reason          可读说明（写入结果集与响应，便于理解）
    """
    configured = normalize_answer_language((enriched or {}).get("answer_language"))
    is_en, domain = is_english_task(question, enriched, detected)
    if configured == "english" and is_en:
        return {
            "configured": "english", "language": "english", "english_applied": True,
            "downgraded": False, "domain": domain,
            "reason": "画像设为全英语，且本题为英语类问题 → 全英语讲解生效。",
        }
    if configured == "english" and not is_en:
        return {
            "configured": "english", "language": "bilingual", "english_applied": False,
            "downgraded": True, "domain": domain,
            "reason": (f"画像虽设为全英语，但本题为『{domain}』类问题（非英语）；"
                       "为避免孩子『知识没懂、语言也不懂』，已自动回落为中英结合。"),
        }
    return {
        "configured": "bilingual", "language": "bilingual", "english_applied": False,
        "downgraded": False, "domain": domain,
        "reason": "画像设为中英结合（默认），便于使用者（父母/长辈）理解与辅导。",
    }


def enrich(profile):
    """把原始画像补充成 EnrichedProfile（dict）。

    入参示例：
    {
      "profile_id": "p1",
      "audience": {"role": "孩子", "birth": "2020-06", "grade": "幼儿园大班",
                   "gender": "女"},
      "speaker":  {"role": "爷爷", "birth": "1955-03", "education": "小学"},
      "domain": "英语"
    }

    受众可带 gender（男/女）：仅作 AI 选锚点时的初始兴趣倾向参考，
    不写死具体类比；最终以知识水平评估出的、孩子真正熟悉的事物为准。
    """
    warnings = []
    p = dict(profile or {})
    aud = dict(p.get("audience") or {})
    spk = dict(p.get("speaker") or {})

    aud_age = age_from_birth(aud.get("birth"))
    stage, grade_band = stage_from_grade(aud.get("grade"))
    age_band = _band_from_age(aud_age)

    # 冲突：班级推断年龄段 与 出生年月推断年龄段 不一致 → 以班级为准
    if grade_band and age_band and grade_band != age_band:
        warnings.append(
            f"受众出生年月推算约{aud_age}岁({age_band})，但班级『{aud.get('grade')}』对应{grade_band}；已按班级取值，请父母核对。"
        )
    final_band = grade_band or age_band or "5-6"
    if not grade_band and not age_band:
        warnings.append("受众缺少有效出生年月与班级，已用默认年龄段 5-6 兜底。")

    spk_age = age_from_birth(spk.get("birth"))
    spk_style = style_from_education(spk.get("education"))

    gender = aud.get("gender") or p.get("gender")
    interest_hint = interest_hint_from_gender(gender)

    enriched = {
        "profile_id": p.get("profile_id"),
        "audience": {
            **aud,
            "gender": gender,
            "interest_hint": interest_hint,
            "age_years": aud_age,
            "stage": stage,
            "age_band": final_band,
        },
        "speaker": {
            **spk,
            "age_years": spk_age,
            "expression_style": spk_style,
        },
        "domain": p.get("domain") or "通用",
        "answer_language": normalize_answer_language(p.get("answer_language") or aud.get("answer_language")),
        "warnings": warnings,
    }
    return enriched
