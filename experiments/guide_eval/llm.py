#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3：用本地 Qwen2.5-3B 做"看错答 → 判错因 → 说一句老人能说的话"。

刻意与线上系统解耦：
- 只给题干、正确答案、孩子已知词、年龄、孩子的错答，不给任何本题错因提示；
- 错因集合固定为 6 类，模型必须只选一个（不许"都可能"）；
- 同一条 prompt 结构跑全部 20 条，不做逐例调参 —— 否则测出来是调参能力。
"""
import json
import re

SYSTEM = """你是一位有 20 年经验的小学低年级老师，正在帮一位奶奶判断孩子错在哪。
你只能从下面 6 类错因里选 1 个，不许说"可能"：
vocab_unknown（这个词/知识点孩子根本没学过，缺挂靠点）
word_confusion（混词：形近、义近、同类词，或角色/部位/方位边界不清）
grammar_form（单复数、人称、时态、冠词这类形态用错）
spelling_phonics（拼写、字母组合、平翘舌、声调、笔画写错）
comprehension（没读懂题目要求，或没抓住题干里的线索词）
careless（孩子其实会，只是粗心/看错/数错）

判断顺序：先看孩子写的和正确答案是什么关系，再看题干里有没有被忽略的线索，
最后才考虑"是不是没学过"。不要把所有错都归成"没学过"。

输出严格 JSON，不要解释：
{"cause": "上面 6 个之一", "obstacle": "卡住的具体点，12 字以内",
 "say": "奶奶可以直接说的第一句话，口语，不用术语",
 "ask": "奶奶接着问孩子的一个问题",
 "check": "怎么确认孩子会了，一句话"}"""


def build_messages(item, child):
    known = "、".join(child["known"]) if child["known"] else "（无记录）"
    user = f"""年级：{child['grade']} 年级（{child['age_months']} 个月大）
孩子已认识：{known}
题目：{item['stem']}
正确答案：{item['key']}
孩子的答案：{item['raw']}
请判断错因并给出引导。"""
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": user}]


def parse(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if d.get("cause") not in {"vocab_unknown", "word_confusion", "grammar_form",
                              "spelling_phonics", "comprehension", "careless"}:
        return None
    return d


def run(items, children, model_path, verbose=True):
    from llama_cpp import Llama
    llm = Llama(model_path=model_path, n_ctx=2048, n_threads=4, verbose=False)
    rows = []
    for item in items:
        child = children[item["child"]]
        out = llm.create_chat_completion(
            messages=build_messages(item, child),
            temperature=0.0, max_tokens=260,
        )
        text = out["choices"][0]["message"]["content"]
        d = parse(text)
        if verbose:
            print(f"  {item['id']} -> {d['cause'] if d else 'PARSE_FAIL'} "
                  f"(gold {item['gold']})", flush=True)
        rows.append({
            "strategy": "S3_本地3B诊断",
            "item_id": item["id"],
            "cause": d["cause"] if d else None,
            "obstacle": d.get("obstacle") if d else None,
            "recipe_id": None, "hook_type": None,
            "guide": {"say": d.get("say", ""), "ask": d.get("ask", ""), "check": d.get("check", "")} if d else
                     {"say": "", "ask": "", "check": ""},
            "raw": text[:300],
        })
    return rows
