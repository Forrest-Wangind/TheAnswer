#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑 4 条策略，输出对照表 + 盲评清单。

用法：
  python run_eval.py                 # 只跑 S0/S1/S2（零依赖，1 秒）
  python run_eval.py --llm           # 追加 S3（本地 3B 诊断）与 S4（3B 诊断+规则配方）
"""
import argparse
import csv
import json
import os
import sys

import data
import pipeline

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
CAUSE_TO_HOOK = pipeline.CAUSE_TO_HOOK


def score(rows):
    n = len(rows)
    with_cause = [r for r in rows if r["cause"]]
    gold_of = {i["id"]: i["gold"] for i in data.ITEMS}
    lenient = sum(1 for r in with_cause if r["cause"] in gold_of[r["item_id"]])
    strict = sum(1 for r in with_cause if r["cause"] == gold_of[r["item_id"]][0])
    with_hook = [r for r in rows if r["hook_type"]]
    hook_hit = 0
    for r in with_hook:
        gold = gold_of[r["item_id"]]
        if r["hook_type"] == CAUSE_TO_HOOK.get(gold[0]):
            hook_hit += 1
    k = len(with_cause) or 1
    return {
        "n": n,
        "cause_acc": lenient / k,
        "cause_strict": strict / k,
        "cause_n": len(with_cause),
        "hook_acc": hook_hit / len(with_hook) if with_hook else None,
        "hook_n": len(with_hook),
        "parse_fail": sum(1 for r in rows if r["cause"] is None) / n,
    }


def confusion(rows):
    labels = list(data.CAUSES)
    mat = {g: {p: 0 for p in labels + ["(未判)"]} for g in labels}
    for r in rows:
        gold = next(i["gold"] for i in data.ITEMS if i["id"] == r["item_id"])[0]
        mat[gold][r["cause"] or "(未判)"] += 1
    return mat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存，重跑模型")
    ap.add_argument("--model", default="../reranker_bench/models/qwen2.5-3b-instruct-q4_k_m.gguf")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    all_rows = []
    for item in data.ITEMS:
        child = data.CHILDREN[item["child"]]
        for strat in pipeline.STRATEGIES:
            r = strat(item, child)
            r["item_id"] = item["id"]
            r["subject"] = item["subject"]
            r["stem"] = item["stem"]
            r["raw"] = item["raw"]
            r["key"] = item["key"]
            r["gold"] = item["gold"]
            all_rows.append(r)

    if args.llm:
        cache = os.path.join(OUT, "llm_raw.json")
        import llm as llm_mod
        if os.path.exists(cache) and not args.refresh:
            s3 = json.load(open(cache, encoding="utf-8"))
            print(f"复用缓存 {cache}（--refresh 可重跑模型）", flush=True)
        else:
            if not os.path.exists(args.model):
                print(f"模型不存在：{args.model}")
                sys.exit(1)
            print("跑本地 3B 诊断…", flush=True)
            s3 = llm_mod.run(data.ITEMS, data.CHILDREN, args.model)
            json.dump(s3, open(cache, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        # 先把题面字段补齐到 s3，再派生 S4（否则 S4 缺 subject）
        for r in s3:
            item = next(i for i in data.ITEMS if i["id"] == r["item_id"])
            r["subject"] = item["subject"]
            r["stem"] = item["stem"]
            r["raw"] = item["raw"]
            r["key"] = item["key"]
            r["gold"] = item["gold"]
        all_rows.extend(s3)
        # S4 = 3B 诊断 + 规则配方检索（产品最可能采用的组合）
        for r in s3:
            item = next(i for i in data.ITEMS if i["id"] == r["item_id"])
            child = data.CHILDREN[item["child"]]
            if not r["cause"]:
                continue
            recipe = pipeline.select_recipe(item, child, r["cause"])
            r4 = dict(r)
            r4["strategy"] = "S4_3B诊断+规则配方"
            r4["recipe_id"] = recipe["id"] if recipe else None
            r4["hook_type"] = recipe["hook_type"] if recipe else None
            r4["rule_guide"] = pipeline.render_guide(item, child, r["cause"], recipe)
            all_rows.append(r4)

    # ---- 汇总 ----
    by_strat = {}
    for r in all_rows:
        by_strat.setdefault(r["strategy"], []).append(r)

    print(f"\n{'策略':<22}{'错因命中(宽)':>14}{'(严)':>8}{'配方类型命中':>12}{'解析失败':>10}")
    print("-" * 68)
    summary = {}
    for name, rows in by_strat.items():
        s = score(rows)
        summary[name] = s
        ca = f"{s['cause_acc']:.0%}" if s["cause_acc"] is not None else "—"
        cs = f"{s['cause_strict']:.0%}" if s["cause_acc"] is not None else "—"
        ha = f"{s['hook_acc']:.0%}({s['hook_n']})" if s["hook_acc"] is not None else "—"
        print(f"{name:<22}{ca:>14}{cs:>8}{ha:>12}{s['parse_fail']:>10.0%}")

    # 分科
    print(f"\n{'策略':<22}{'英语':>10}{'语文':>10}")
    print("-" * 44)
    for name, rows in by_strat.items():
        out = []
        for sub in ("english", "chinese"):
            rs = [r for r in rows if r["subject"] == sub and r["cause"]]
            if not rs:
                out.append("—")
                continue
            hit = sum(1 for r in rs if r["cause"] in next(i["gold"] for i in data.ITEMS if i["id"] == r["item_id"]))
            out.append(f"{hit / len(rs):.0%}")
        print(f"{name:<22}{out[0]:>10}{out[1]:>10}")

    # 混淆矩阵（只对 S2 与 S3）
    for name in ("S2_诊断后配配方", "S3_本地3B诊断"):
        if name not in by_strat:
            continue
        print(f"\n【{name}】行=真值 列=预测")
        mat = confusion(by_strat[name])
        cols = [c for c in data.CAUSES if any(mat[g][c] for g in data.CAUSES)] + ["(未判)"]
        print("  " + "真值\\预测".ljust(18) + "".join(c[:8].ljust(10) for c in cols))
        for g in data.CAUSES:
            row = [mat[g][c] for c in cols]
            if not any(row):
                continue
            print("  " + g.ljust(18) + "".join(str(v).ljust(10) for v in row))

    # ---- 落盘 ----
    with open(os.path.join(OUT, "results.jsonl"), "w", encoding="utf-8") as f:
        for r in all_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with open(os.path.join(OUT, "comparison.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "subject", "stem", "key", "raw", "gold",
                    "strategy", "cause", "hook_type", "say", "ask", "check"])
        for r in all_rows:
            w.writerow([r["item_id"], r["subject"], r["stem"], r["key"], r["raw"],
                        "/".join(r["gold"]), r["strategy"], r["cause"] or "",
                        r["hook_type"] or "", r["guide"]["say"], r["guide"]["ask"],
                        r["guide"]["check"]])

    with open(os.path.join(OUT, "blind_review.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "gold", "strategy", "say", "ask", "check",
                    "评分_对准错因1-3", "评分_老人能说出口1-3", "评分_适龄1-3", "备注"])
        for r in sorted(all_rows, key=lambda x: (x["item_id"], x["strategy"])):
            if r["strategy"] == "S0_只给答案":
                continue
            w.writerow([r["item_id"], "/".join(r["gold"]), r["strategy"],
                        r["guide"]["say"], r["guide"]["ask"], r["guide"]["check"], "", "", "", ""])

    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), ensure_ascii=False, indent=1)
    print(f"\n已写入 out/results.jsonl / comparison.csv / blind_review.csv / summary.json")


if __name__ == "__main__":
    main()
