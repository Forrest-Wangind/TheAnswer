#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用本地 3B 量化模型跑"两个问题是否同类"的判定，对照人工标准答案。

判据刻意与线上系统解耦：不问"像不像"，只问"答案能否共用"。
few-shot 里固定放三类边界（同义改写 / 实例↔上位 / 并列具体词），
每个案例用完全相同的 prompt，不做逐例调参——否则测出来的是调参能力。
"""
import glob
import json
import re
import sys
import time

from llama_cpp import Llama

SYSTEM = """你是问题聚类判定器。判断 Q1 与 Q2 是否属于同一问题簇。
判据不是文本相似度，而是：回答 Q1 的答案能否直接用于 Q2。
三类关系必须区分：
- 等价：同义改写、中英对照、实例与上位概念（如 he/she 与"第三人称代词"）→ same_cluster = true
- 并列：两个不同的具体对象（如用 A 生成视频 与 用 B 生成视频）→ same_cluster = false
- 相近但不等价：语义相邻的不同概念（如"王子"与"国王"）→ same_cluster = false
只输出 JSON，不要解释：
{"same_cluster": true 或 false, "reason": "不超过20字的依据"}"""

FEWSHOT = [
    ("孩子怕考试怎么办", "小孩考试焦虑怎么缓解", '{"same_cluster": true, "reason": "同义改写，答案可共用"}'),
    ("使用he、she生成视频讲代词", "用英文第三人称代词做视频", '{"same_cluster": true, "reason": "he/she 是第三人称代词的实例"}'),
    ("用prince生成一段视频", "用king、queen生成一段视频", '{"same_cluster": false, "reason": "并列的不同词，视频内容不同"}'),
]

CASES = [
    ("weird vs 诡异", "使用weird生成一段英文视频便于孩子学习这个单词",
     "使用诡异生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("happy vs 开心", "使用happy生成一段英文视频便于孩子学习这个单词",
     "使用开心生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("prince vs 王子", "使用prince生成一段英文视频便于孩子学习这个单词",
     "使用王子生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("prince vs king/queen", "使用prince生成一段视频便于孩子理解这个单词的意思",
     "使用king, queen生成一段通俗易懂的影像便于孩子理解这些单词的含义", False),
    ("princess vs 王子", "使用princess生成一段英文视频便于孩子学习这个单词",
     "使用王子生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", False),
    ("prince vs 国王", "使用prince生成一段视频", "使用国王生成一段视频", False),
    ("he/she vs 第三人称代词", "使用he、she生成一段视频便于孩子区分这些单词",
     "使用英文第三人称代词生成一段通俗易懂的视频便于孩子理解这些单词的含义", True),
    ("考试怕 vs 考试焦虑", "孩子怕考试怎么办", "小孩考试焦虑怎么缓解", True),
    ("虚拟语气 讲 vs 练习", "虚拟语气怎么讲", "虚拟语气练习题", False),
    ("模态替换 视频 vs 文本", "使用weird生成一段视频", "使用weird生成一段文本对话", False),
    ("番茄 vs 西红柿", "番茄炒蛋怎么做", "西红柿炒鸡蛋的做法", True),
    ("同词不同义 bank", "bank是什么意思", "河岸的英文怎么说", False),
]


def build_messages(q1, q2):
    msgs = [{"role": "system", "content": SYSTEM}]
    for a, b, ans in FEWSHOT:
        msgs.append({"role": "user", "content": f"Q1: {a}\nQ2: {b}"})
        msgs.append({"role": "assistant", "content": ans})
    msgs.append({"role": "user", "content": f"Q1: {q1}\nQ2: {q2}"})
    return msgs


def parse_verdict(text):
    """从模型输出里取 same_cluster；容忍 JSON 前后的多余文字。"""
    m = re.search(r"\{.*?\}", text, re.S)
    if m:
        try:
            return bool(json.loads(m.group(0)).get("same_cluster")), m.group(0)
        except json.JSONDecodeError:
            pass
    m = re.search(r"same_cluster\s*[:：]\s*(true|false)", text, re.I)
    if m:
        return m.group(1).lower() == "true", text.strip()[:120]
    return None, text.strip()[:120]


def main():
    paths = glob.glob("models/**/*.gguf", recursive=True)
    if not paths:
        print("未找到 gguf 模型文件"); sys.exit(1)
    path = paths[0]
    print(f"模型: {path}", flush=True)
    llm = Llama(model_path=path, n_ctx=2048, n_threads=4, verbose=False)

    ok = 0
    rows = []
    for name, q1, q2, want in CASES:
        t0 = time.time()
        out = llm.create_chat_completion(
            messages=build_messages(q1, q2),
            temperature=0.0, max_tokens=80,
        )
        text = out["choices"][0]["message"]["content"]
        got, raw = parse_verdict(text)
        hit = (got == want)
        ok += hit
        dt = time.time() - t0
        rows.append({"case": name, "want": want, "got": got, "ok": hit,
                     "sec": round(dt, 1), "raw": raw})
        flag = "OK  " if hit else ("NULL" if got is None else "FAIL")
        print(f"[{flag}] {name:24s} 期望={want} 实得={got}  {dt:.1f}s  {raw[:70]}", flush=True)

    total = len(CASES)
    print(f"\n准确率 {ok}/{total} = {ok/total:.1%}")
    print(f"平均耗时 {sum(r['sec'] for r in rows)/total:.1f}s/例")
    json.dump(rows, open("data/llm_bench_3b.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
