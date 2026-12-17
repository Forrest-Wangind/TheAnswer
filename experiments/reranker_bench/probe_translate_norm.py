#!/usr/bin/env python3
"""翻译对齐 + 同语言同义归一 的完整验证。

思路：先把英文实体翻成中文（统一语言），再用"中文同义词归一"判断是否等价。
这比跨语言向量相似更可靠：prince↔王子 精确对应，prince↔国王 明确不同。
"""
import re

from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

MODEL = "Helsinki-NLP/opus-mt-en-zh"

# 中文同义归一（概念键）。模拟"同语言同义词"这一层的处理。
ZH_SYNONYM = {
    "快乐": "开心", "高兴": "开心", "愉快": "开心", "开心": "开心",
    "悲伤": "难过", "伤心": "难过", "难过": "难过",
    "教师": "老师", "老师": "老师",
    "漂亮": "漂亮", "美丽": "漂亮", "好看": "漂亮",
    "苹果": "苹果", "书": "书", "书本": "书",
    "王子": "王子", "公主": "公主", "国王": "国王", "王后": "王后",
}

SYN = [("happy", "开心"), ("sad", "难过"), ("teacher", "老师"),
       ("apple", "苹果"), ("beautiful", "漂亮"), ("prince", "王子"),
       ("glad", "开心"), ("joyful", "开心")]
ANT = [("prince", "国王"), ("prince", "王后"), ("happy", "难过"),
       ("sad", "开心"), ("teacher", "苹果")]


def clean_repeat(s):
    """去掉单词翻译产生的连续重复，如 '快乐快乐'->'快乐'，'K 国王'->'国王'。"""
    s = s.strip()
    # 去掉孤立英文字母残留（如 'K'、'Q'）
    s = re.sub(r"\b[A-Za-z]\b", "", s).strip()
    # 连续重复的中文块
    m = re.match(r"^(.+?)\1+$", s)
    if m:
        s = m.group(1)
    # 空格分隔的重复，如 '教师 教师 教师'
    parts = [p for p in s.split() if p]
    if len(parts) > 1 and len(set(parts)) == 1:
        s = parts[0]
    return s.strip()


def norm(zh):
    return ZH_SYNONYM.get(zh, zh)


def main():
    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSeq2SeqLM.from_pretrained(MODEL)
    model.eval()

    def translate(w):
        out = model.generate(**tok(w, return_tensors="pt"), max_new_tokens=16, num_beams=4)
        return clean_repeat(tok.decode(out[0], skip_special_tokens=True))

    print("== 翻译 → 清洗 → 同义归一 ==")
    cache = {}
    for en, _ in SYN + ANT:
        if en not in cache:
            raw = translate(en)
            cache[en] = (raw, norm(raw))
            print(f"  {en:10s} raw={raw:8s} -> 归一={cache[en][1]}")

    print("\n== 判定：归一后是否相同 ==")
    ok = 0
    for en, zh in SYN:
        got = cache[en][1]
        hit = got == norm(zh)
        ok += hit
        print(f"  [{'OK ' if hit else 'MISS'}] {en:10s}({got}) vs {zh}({norm(zh)})  应同义")
    for en, zh in ANT:
        got = cache[en][1]
        hit = got != norm(zh)
        ok += hit
        print(f"  [{'OK ' if hit else 'FP  '}] {en:10s}({got}) vs {zh}({norm(zh)})  应不同")
    total = len(SYN) + len(ANT)
    print(f"\n总正确 {ok}/{total}")


if __name__ == "__main__":
    main()
