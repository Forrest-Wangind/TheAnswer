#!/usr/bin/env python3
"""探针：跨语言实体先翻译成统一语言，再做字面匹配，能否判断同义。

验证三件事：
1. 英→中翻译能否把 happy/开心 这类同义对翻成一致字面
2. 翻译后字面匹配能否拆开 prince/国王 这类近义不同词（向量模型的软肋）
3. 一词多译（happy→开心/快乐/高兴）是否会引入新的不一致
"""
import sys

from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

MODEL = sys.argv[1] if len(sys.argv) > 1 else "Helsinki-NLP/opus-mt-en-zh"

WORDS = ["happy", "sad", "teacher", "apple", "beautiful", "prince",
         "princess", "king", "queen", "book", "glad", "joyful"]

# 目标中文（问题 B 一侧的实体）
TARGETS = {"happy": "开心", "sad": "难过", "teacher": "老师", "apple": "苹果",
           "beautiful": "漂亮", "prince": "王子", "princess": "公主",
           "king": "国王", "queen": "王后", "book": "书"}


def main():
    print(f"加载翻译模型：{MODEL}\n", flush=True)
    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSeq2SeqLM.from_pretrained(MODEL)
    model.eval()

    print("== 英→中翻译结果 ==")
    translated = {}
    for w in WORDS:
        inputs = tok(w, return_tensors="pt")
        out = model.generate(**inputs, max_new_tokens=16, num_beams=4)
        zh = tok.decode(out[0], skip_special_tokens=True).strip()
        translated[w] = zh
        tgt = TARGETS.get(w, "—")
        hit = "==" if zh == tgt else "!="
        print(f"  {w:10s} -> {zh:10s}  目标={tgt:6s} {hit}", flush=True)

    print("\n== 翻译后字面匹配判定（同义=译名完全相同）==")
    syn = [("happy", "开心"), ("sad", "难过"), ("teacher", "老师"),
           ("apple", "苹果"), ("beautiful", "漂亮"), ("prince", "王子")]
    ant = [("prince", "国王"), ("prince", "王后"), ("happy", "难过")]
    for en, zh in syn:
        t = translated.get(en, "")
        print(f"  [{'OK ' if t == zh else 'MISS'}] {en:8s}->{t:8s} vs {zh:6s} (应同义)", flush=True)
    for en, zh in ant:
        t = translated.get(en, "")
        print(f"  [{'OK ' if t != zh else 'FP  '}] {en:8s}->{t:8s} vs {zh:6s} (应不同)", flush=True)


if __name__ == "__main__":
    main()
