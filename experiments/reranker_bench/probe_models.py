#!/usr/bin/env python3
"""独立探针：只测模型对"中英同义/异义"的区分能力，不涉及槽位规则。

目的：回答"换词就错，是模型问题还是规则问题"。
- 同义对（英词 ↔ 中文译名）应给高分
- 异义对（不同词/反义）应给低分
对每个模型输出配对分数与"AUC 式"区分度，供人工判断泛化能力。
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

HF = "https://hf-mirror.com"

# 同义对：英文词 ↔ 中文译名（同一概念，应判同类）
SYN = [
    ("happy", "开心"), ("sad", "难过"), ("teacher", "老师"),
    ("apple", "苹果"), ("beautiful", "漂亮"), ("angry", "生气"),
    ("prince", "王子"), ("book", "书"),
]
# 异义对：不同概念（应判不同类）——含"语义相近但不同词"的难例
ANT = [
    ("happy", "难过"), ("happy", "生气"), ("prince", "国王"),
    ("prince", "王后"), ("apple", "老师"),
]

TMPL_A = "使用{q}生成一段英文视频便于孩子学习这个单词"
TMPL_B = "使用{c}生成一段通俗易懂的英文视频便于孩子理解这个单词的含义"


def load(repo):
    tok = AutoTokenizer.from_pretrained(repo, trust_remote_code=True, cache_dir=None)
    model = AutoModelForSequenceClassification.from_pretrained(repo, trust_remote_code=True)
    model.eval()
    with torch.no_grad():
        p = tok([("probe", "probe")], return_tensors="pt", truncation=True, max_length=64)
        single = model(**p).logits.shape[-1] == 1
    return tok, model, single


def score(tok, model, single, q1, q2):
    with torch.no_grad():
        enc = tok([(q1, q2)], padding=True, truncation=True, max_length=128, return_tensors="pt")
        logits = model(**enc).logits
        if single:
            return float(torch.sigmoid(logits.squeeze(-1)).numpy()[0])
        return float(torch.softmax(logits, dim=-1)[0, 1].numpy())


def run(repo, tag):
    print(f"\n===== {tag} :: {repo} =====", flush=True)
    tok, model, single = load(repo)
    print(f"logit: {'sigmoid' if single else 'softmax'}", flush=True)
    syn_scores, ant_scores = [], []
    print("-- 同义对（应高）--", flush=True)
    for en, zh in SYN:
        s = score(tok, model, single, TMPL_A.format(q=en), TMPL_B.format(c=zh))
        syn_scores.append(s)
        flag = "OK " if s >= 0.5 else "MISS"
        print(f"  [{flag}] {en:10s} vs {zh:6s} = {s:.4f}", flush=True)
    print("-- 异义对（应低）--", flush=True)
    for en, zh in ANT:
        s = score(tok, model, single, TMPL_A.format(q=en), TMPL_B.format(c=zh))
        ant_scores.append(s)
        flag = "OK " if s < 0.5 else "FP  "
        print(f"  [{flag}] {en:10s} vs {zh:6s} = {s:.4f}", flush=True)
    # 简易区分度：同义均值 - 异义均值（越大越好，>0 表示能分开）
    gap = np.mean(syn_scores) - np.mean(ant_scores)
    syn_ok = sum(s >= 0.5 for s in syn_scores)
    ant_ok = sum(s < 0.5 for s in ant_scores)
    print(f"-- 汇总：同义命中 {syn_ok}/{len(SYN)}，异义正确 {ant_ok}/{len(ANT)}，"
          f"均值差={gap:.3f} --", flush=True)
    return {"tag": tag, "repo": repo, "syn_ok": syn_ok, "n_syn": len(SYN),
            "ant_ok": ant_ok, "n_ant": len(ANT), "gap": round(float(gap), 4)}


if __name__ == "__main__":
    repos = [
        ("bge-reranker-base", "BAAI/bge-reranker-base"),
        ("lcqmc-bert-base", "WangA/bert-base-finetuned-lcqmc-chinese"),
    ]
    # 允许命令行追加模型 repo
    for extra in sys.argv[1:]:
        repos.append((extra.split("/")[-1], extra))
    results = [run(r, t) for t, r in repos]
    print("\n===== SUMMARY =====", flush=True)
    print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)
