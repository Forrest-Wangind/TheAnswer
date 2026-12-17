#!/usr/bin/env python3
"""换模型测试：用句向量（embedding）模型替代 reranker，判断词义等价能力。

不修改业务代码，仅独立探针。对比点：
- 词级余弦相似度（同义应高、异义应低、难例 prince/国王 应中等而非满分）
- 整句余弦相似度（看是否比 reranker 更抗模板噪声）

模型需支持中英跨语言。默认 intfloat/multilingual-e5-small（约 470MB）。
没装 sentence-transformers，这里用 transformers + mean pooling 手算余弦。
"""
import sys

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

REPO = sys.argv[1] if len(sys.argv) > 1 else "intfloat/multilingual-e5-small"

SYN = [("happy", "开心"), ("sad", "难过"), ("teacher", "老师"),
       ("apple", "苹果"), ("beautiful", "漂亮"), ("prince", "王子")]
ANT = [("happy", "难过"), ("happy", "生气"), ("prince", "国王"),
       ("prince", "王后"), ("apple", "老师")]

TMPL_A = "使用{q}生成一段英文视频便于孩子学习这个单词"
TMPL_B = "使用{c}生成一段通俗易懂的英文视频便于孩子理解这个单词的含义"


def load(repo):
    tok = AutoTokenizer.from_pretrained(repo)
    model = AutoModel.from_pretrained(repo)
    model.eval()
    return tok, model


def embed(tok, model, texts, prefix=""):
    """mean pooling + L2 归一化。E5 系列需要 query:/passage: 前缀。"""
    inputs = tok([prefix + t for t in texts], padding=True, truncation=True,
                 max_length=128, return_tensors="pt")
    with torch.no_grad():
        out = model(**inputs).last_hidden_state  # [B, T, H]
    mask = inputs["attention_mask"].unsqueeze(-1).float()
    summed = (out * mask).sum(1)
    cnt = mask.sum(1).clamp(min=1e-9)
    emb = summed / cnt
    emb = torch.nn.functional.normalize(emb, p=2, dim=1)
    return emb.numpy()


def cos(a, b):
    return float(np.dot(a, b))


def eval_pairs(tok, model, pairs, label, prefix):
    embs = {}
    for a, b in pairs:
        va = embed(tok, model, [a], prefix)[0]
        vb = embed(tok, model, [b], prefix)[0]
        embs[(a, b)] = cos(va, vb)
    vals = list(embs.values())
    print(f"== {label} ==")
    for (a, b), v in embs.items():
        print(f"  {a:10s} vs {b:8s} = {v:.4f}")
    return np.mean(vals), embs


def main():
    print(f"加载模型：{REPO}\n", flush=True)
    tok, model = load(REPO)
    # E5 要求 query:/passage: 前缀；multilingual-e5 对中文英文统一处理
    prefix = "query: " if "e5" in REPO.lower() else ""

    print("### 词级 ###", flush=True)
    syn_mean, _ = eval_pairs(tok, model, SYN, "同义对（应高，理想 >0.85）", prefix)
    ant_mean, _ = eval_pairs(tok, model, ANT, "异义对（应低，难例 prince/国王 应明显低于同义）", prefix)
    print(f"\n词级汇总：同义均值={syn_mean:.3f} 异义均值={ant_mean:.3f} 差值={syn_mean-ant_mean:.3f}\n")

    print("### 整句 ###", flush=True)
    syn_q = [(TMPL_A.format(q=q), TMPL_B.format(c=c)) for q, c in SYN]
    ant_q = [(TMPL_A.format(q=q), TMPL_B.format(c=c)) for q, c in ANT]
    syn_mean2, _ = eval_pairs(tok, model, syn_q, "同义整句", prefix)
    ant_mean2, _ = eval_pairs(tok, model, ant_q, "异义整句", prefix)
    print(f"\n整句汇总：同义均值={syn_mean2:.3f} 异义均值={ant_mean2:.3f} 差值={syn_mean2-ant_mean2:.3f}")


if __name__ == "__main__":
    main()
