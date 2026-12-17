#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 6 类错因合并成 3 类，用同一批预测重新计分（不改 prompt、不重跑模型）。

3 类：A_unknown（没学过）/ B_confusion（混了或没抓住线索）/ C_rule（规则没用对）
careless 降为附注，不参与计分。

这一步回答：3B 的 75% 是"能力上限"还是"被过细的类别口径拖低"。
"""
import json

MAP3 = {
    "vocab_unknown": "A_unknown",
    "word_confusion": "B_confusion",
    "comprehension": "B_confusion",
    "grammar_form": "C_rule",
    "spelling_phonics": "C_rule",
    "careless": None,          # 附注，不计分
}

rows = [json.loads(l) for l in open("out/results.jsonl", encoding="utf-8")]
for name in ("S2_诊断后配配方", "S3_本地3B诊断"):
    rs = [r for r in rows if r["strategy"] == name]
    hit = n = 0
    misses = []
    for r in rs:
        golds = {MAP3[g] for g in r["gold"]} - {None}
        pred = MAP3.get(r["cause"])
        if not golds:
            continue
        n += 1
        if pred in golds:
            hit += 1
        else:
            misses.append((r["item_id"], sorted(golds), pred))
    print(f"{name}: 3类命中 {hit}/{n} = {hit / n:.0%}")
    for m in misses:
        print(f"   MISS {m[0]}  真值={m[1]}  预测={m[2]}")
