#!/usr/bin/env python3
"""词级探针：不做整句模板，直接把两个"词"喂给 reranker，
看模型能否区分同义/异义。用于判断主因是"整句模板噪声"还是"词义对齐弱"。
"""
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

REPO = "BAAI/bge-reranker-base"

SYN = [("happy", "开心"), ("sad", "难过"), ("teacher", "老师"),
       ("apple", "苹果"), ("beautiful", "漂亮"), ("prince", "王子")]
ANT = [("happy", "难过"), ("happy", "生气"), ("prince", "国王"),
       ("prince", "王后"), ("apple", "老师")]


def main():
    tok = AutoTokenizer.from_pretrained(REPO, trust_remote_code=True)
    model = AutoModelForSequenceClassification.from_pretrained(REPO, trust_remote_code=True)
    model.eval()

    def sc(a, b):
        with torch.no_grad():
            enc = tok([(a, b)], padding=True, truncation=True, max_length=32, return_tensors="pt")
            return float(torch.sigmoid(model(**enc).logits.squeeze(-1)).numpy()[0])

    print("== 词级：同义对（应高）==")
    syn = []
    for a, b in SYN:
        s = sc(a, b); syn.append(s)
        print(f"  {'OK ' if s>=0.5 else 'MISS'} {a:10s} vs {b:6s} = {s:.4f}")
    print("== 词级：异义对（应低）==")
    ant = []
    for a, b in ANT:
        s = sc(a, b); ant.append(s)
        print(f"  {'OK ' if s<0.5 else 'FP  '} {a:10s} vs {b:6s} = {s:.4f}")
    import numpy as np
    print(f"\n词级汇总：同义均值={np.mean(syn):.3f} 异义均值={np.mean(ant):.3f} "
          f"差值={np.mean(syn)-np.mean(ant):.3f}")


if __name__ == "__main__":
    main()
