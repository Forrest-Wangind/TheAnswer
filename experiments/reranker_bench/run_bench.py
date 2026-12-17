#!/usr/bin/env python3
"""对照实验：bge-reranker-base vs LCQMC 微调 bert-base。

在同一评测集上逐对打分，扫阈值算 precision/recall/F1，按 domain 分组报告。
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

BASE = Path(__file__).parent
DATA = BASE / "data"
HF = "https://hf-mirror.com"

# 候选模型：(名称, repo_id)
# 注意：bge-reranker-base 为单 logit（sigmoid），WangA 为二分类（softmax, label1=similar）
MODELS = [
    ("bge-reranker-base", "BAAI/bge-reranker-base"),
    ("lcqmc-bert-base (WangA)", "WangA/bert-base-finetuned-lcqmc-chinese"),
]


def load_eval():
    pairs = []
    with open(DATA / "eval_pairs.jsonl", encoding="utf-8") as f:
        for line in f:
            pairs.append(json.loads(line))
    return pairs


def score_pairs(model_name, repo_id, pairs, batch_size=16, max_len=128):
    print(f"\n=== 加载 {model_name} ===", flush=True)
    tok = AutoTokenizer.from_pretrained(repo_id, trust_remote_code=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        repo_id, trust_remote_code=True
    )
    model.eval()
    model.to("cpu")
    torch.set_num_threads(4)

    # 先探一次输出维度，决定用 sigmoid 还是 softmax
    with torch.no_grad():
        probe = tok([(pairs[0]["q1"], pairs[0]["q2"])], return_tensors="pt",
                    truncation=True, max_length=max_len)
        n_out = model(**probe).logits.shape[-1]
    single_logit = (n_out == 1)
    print(f"  logits 维度={n_out} -> 使用 {'sigmoid(单logit)' if single_logit else 'softmax(二分类)'}",
          flush=True)

    scores = []
    t0 = time.time()
    with torch.no_grad():
        for i in range(0, len(pairs), batch_size):
            batch = pairs[i:i + batch_size]
            texts = [(p["q1"], p["q2"]) for p in batch]
            enc = tok(texts, padding=True, truncation=True,
                      max_length=max_len, return_tensors="pt")
            logits = model(**enc).logits
            if single_logit:
                probs = torch.sigmoid(logits.squeeze(-1)).numpy()
            else:
                probs = torch.softmax(logits, dim=-1)[:, 1].numpy()
            scores.extend(probs.tolist())
            if (i // batch_size) % 5 == 0:
                print(f"  {model_name}: {min(i+batch_size,len(pairs))}/{len(pairs)} "
                      f"({time.time()-t0:.1f}s)", flush=True)
    print(f"  {model_name} 打分完成 {time.time()-t0:.1f}s", flush=True)
    return np.array(scores)


def evaluate(scores, labels, domains, prefix=""):
    results = []
    for thr in np.arange(0.50, 0.991, 0.01):
        pred = (scores >= thr).astype(int)
        tp = int(((pred == 1) & (labels == 1)).sum())
        fp = int(((pred == 1) & (labels == 0)).sum())
        fn = int(((pred == 0) & (labels == 1)).sum())
        tn = int(((pred == 0) & (labels == 0)).sum())
        prec = tp / (tp + fp) if tp + fp else 1.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        results.append({"thr": round(float(thr), 2), "tp": tp, "fp": fp, "fn": fn,
                        "tn": tn, "precision": prec, "recall": rec, "f1": f1})
    return results


def summarize(results, labels):
    """给出几条关键工作点。"""
    out = {}
    n_pos = int(labels.sum())
    # 精度 >= 0.95 / 0.98 的最高召回
    for target in (0.95, 0.98):
        elig = [r for r in results if r["precision"] >= target]
        best = max(elig, key=lambda r: r["recall"]) if elig else None
        out[f"prec>={target}"] = best
    # F1 最优
    out["best_f1"] = max(results, key=lambda r: r["f1"])
    return out


def main():
    pairs = load_eval()
    labels = np.array([p["label"] for p in pairs])
    domains = np.array([p["domain"] for p in pairs])
    print(f"评测集 {len(pairs)} 对: "
          f"LCQMC={sum(domains=='lcqmc')}, 教育={sum(domains=='education')}", flush=True)

    report = {"meta": {"n": len(pairs),
                       "n_lcqmc": int(sum(domains == "lcqmc")),
                       "n_edu": int(sum(domains == "education")),
                       "pos": int(labels.sum())}, "models": {}}

    for name, repo in MODELS:
        scores = score_pairs(name, repo, pairs)
        np.save(DATA / f"scores_{name.split()[0].replace('/','_')}.npy", scores)
        m = {"all": summarize(evaluate(scores, labels, domains), labels)}
        for dom in ("lcqmc", "education"):
            mask = domains == dom
            m[dom] = summarize(evaluate(scores[mask], labels[mask], domains[mask]),
                               labels[mask])
            m[dom + "_n"] = int(mask.sum())
        report["models"][name] = m
        # 保存完整 PR 曲线数据供后续画图
        m["pr_all"] = evaluate(scores, labels, domains)
        m["pr_edu"] = evaluate(scores[domains == "education"],
                               labels[domains == "education"], domains[domains == "education"])
        print(f"\n--- {name} 汇总 ---", flush=True)
        for k in ("all", "lcqmc", "education"):
            s = m[k]
            print(f"  [{k}] F1最优 thr={s['best_f1']['thr']} "
                  f"P={s['best_f1']['precision']:.3f} R={s['best_f1']['recall']:.3f} "
                  f"F1={s['best_f1']['f1']:.3f}", flush=True)
            for t in ("prec>=0.95", "prec>=0.98"):
                if s[t]:
                    print(f"       {t}: thr={s[t]['thr']} R={s[t]['recall']:.3f}", flush=True)

    with open(DATA / "bench_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("\n报告写入", DATA / "bench_report.json", flush=True)


if __name__ == "__main__":
    main()
