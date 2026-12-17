#!/usr/bin/env python3
"""本地网页：输入两个问题，判断是否为同一意图（同类问题）。

- 后端：标准库 http.server，无 Flask/FastAPI 依赖。
- 双模型：bge-reranker-base（sigmoid） + LCQMC 微调 bert-base（softmax）。
- 关键设计：bge 绝对分数未校准，不能直接用固定阈值。
  网页展示"经验分布分位"——分数在评测集正例/负例分布中的相对位置，
  再据此给出启发式倾向，并明确标注非校准概率。
"""
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from slot_extract import compare_slots, extract_all, trace_entities

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
HOST, PORT = "127.0.0.1", 8851
HF = "https://hf-mirror.com"

MODELS = [
    ("bge-reranker-base", "BAAI/bge-reranker-base"),
    ("lcqmc-bert-base (WangA)", "WangA/bert-base-finetuned-lcqmc-chinese"),
]

# ---------- 载入参考分布（用于经验分位，而非硬阈值）----------
print("[init] loading reference distributions...", flush=True)
_pairs = [json.loads(l) for l in open(DATA / "eval_pairs.jsonl", encoding="utf-8")]
_labels = np.array([p["label"] for p in _pairs])
_domains = np.array([p["domain"] for p in _pairs])
REF = {}
for _name, _repo in MODELS:
    _key = _name.split()[0]
    _arr = np.load(DATA / f"scores_{_key}.npy")
    REF[_key] = {
        "all": {"pos": _arr[_labels == 1], "neg": _arr[_labels == 0]},
        "lcqmc": {"pos": _arr[(_labels == 1) & (_domains == "lcqmc")],
                  "neg": _arr[(_labels == 0) & (_domains == "lcqmc")]},
        "education": {"pos": _arr[(_labels == 1) & (_domains == "education")],
                      "neg": _arr[(_labels == 0) & (_domains == "education")]},
    }
print(f"[init] reference ready: {len(_pairs)} pairs "
      f"(lcqmc={sum(_domains=='lcqmc')}, edu={sum(_domains=='education')})", flush=True)

# ---------- 懒加载模型 ----------
_cache = {}


def get_model(repo):
    if repo not in _cache:
        print(f"[init] loading model {repo} ...", flush=True)
        t0 = time.time()
        tok = AutoTokenizer.from_pretrained(repo, trust_remote_code=True)
        model = AutoModelForSequenceClassification.from_pretrained(repo, trust_remote_code=True)
        model.eval()
        model.to("cpu")
        torch.set_num_threads(4)
        with torch.no_grad():
            probe = tok([("probe", "probe")], return_tensors="pt",
                        truncation=True, max_length=128)
            single = model(**probe).logits.shape[-1] == 1
        _cache[repo] = (tok, model, single)
        print(f"[init] loaded {repo} ({'sigmoid' if single else 'softmax'}, "
              f"{time.time()-t0:.1f}s)", flush=True)
    return _cache[repo]


def score_one(repo, q1, q2):
    tok, model, single = get_model(repo)
    with torch.no_grad():
        enc = tok([(q1, q2)], padding=True, truncation=True,
                  max_length=128, return_tensors="pt")
        logits = model(**enc).logits
        if single:
            s = float(torch.sigmoid(logits.squeeze(-1)).numpy()[0])
        else:
            s = float(torch.softmax(logits, dim=-1)[0, 1].numpy())
    return s


def char_jaccard(a, b):
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def pct_rank(arr, s):
    """s 在参考分数数组中的经验分位（0-1）。"""
    return float(np.mean(arr <= s))


def isotonic_fit(scores, labels):
    """PAVA 拟合 isotonic 回归：分数 -> 同类概率，单调非降。"""
    order = np.argsort(scores)
    xs = scores[order]
    ys = labels[order].astype(float)
    w = np.ones(len(ys))
    vals = ys.copy()
    i = 0
    while i < len(vals) - 1:
        if vals[i] > vals[i + 1]:
            j = i + 1
            while j + 1 < len(vals) and vals[j] > vals[j + 1]:
                j += 1
            ww = w[i:j + 1].sum()
            vals[i:j + 1] = (vals[i:j + 1] * w[i:j + 1]).sum() / ww
            w[i:j + 1] = ww
            i = i - 1 if i > 0 else i + 1
        else:
            i += 1
    return xs, vals


def isotonic_predict(s, xs, vals):
    return float(np.interp(s, xs, vals, left=vals[0], right=vals[-1]))


# 预拟合各模型 × 各域的 isotonic 校准器
CAL = {}
for _name, _repo in MODELS:
    _key = _name.split()[0]
    _arr = np.load(DATA / f"scores_{_key}.npy")
    for _dom in ("all", "lcqmc", "education"):
        _m = _domains == _dom if _dom != "all" else np.ones(len(_labels), bool)
        CAL[(_key, _dom)] = isotonic_fit(_arr[_m], _labels[_m])


# ---------- 3B 量化模型：仅作参考意见，不参与裁决 ----------
# 实测 9/12，且错误不稳定（交换语序结论会翻转、few-shot 里给过的例子也会判错），
# 因此定位为"人工审核时的第二意见"，默认不调用。
LLM_SYSTEM = """你是问题聚类判定器。判断 Q1 与 Q2 是否属于同一问题簇。
判据不是文本相似度，而是：回答 Q1 的答案能否直接用于 Q2。
三类关系必须区分：
- 等价：同义改写、中英对照、实例与上位概念 → same_cluster = true
- 并列：两个不同的具体对象 → same_cluster = false
- 相近但不等价：语义相邻的不同概念 → same_cluster = false
只输出 JSON：{"same_cluster": true 或 false, "reason": "不超过20字"}"""

LLM_FEWSHOT = [
    ("孩子怕考试怎么办", "小孩考试焦虑怎么缓解",
     '{"same_cluster": true, "reason": "同义改写，答案可共用"}'),
    ("使用he、she生成视频讲代词", "用英文第三人称代词做视频",
     '{"same_cluster": true, "reason": "he/she 是实例"}'),
    ("用prince生成一段视频", "用king、queen生成一段视频",
     '{"same_cluster": false, "reason": "并列的不同词"}'),
]
_llm_cache = {}


def get_llm():
    if "llm" not in _llm_cache:
        from llama_cpp import Llama
        path = next((BASE / "models").glob("*.gguf"))
        print(f"[init] loading local LLM {path.name} ...", flush=True)
        t0 = time.time()
        _llm_cache["llm"] = Llama(model_path=str(path), n_ctx=2048,
                                  n_threads=4, verbose=False)
        print(f"[init] loaded LLM ({time.time()-t0:.1f}s)", flush=True)
    return _llm_cache["llm"]


def llm_judge(q1, q2):
    """3B 模型的参考判定。慢（秒级），只在用户勾选时调用。"""
    msgs = [{"role": "system", "content": LLM_SYSTEM}]
    for a, b, ans in LLM_FEWSHOT:
        msgs.append({"role": "user", "content": f"Q1: {a}\nQ2: {b}"})
        msgs.append({"role": "assistant", "content": ans})
    msgs.append({"role": "user", "content": f"Q1: {q1}\nQ2: {q2}"})

    t0 = time.time()
    r = get_llm().create_chat_completion(messages=msgs, temperature=0.0, max_tokens=100)
    sec = time.time() - t0
    text = r["choices"][0]["message"]["content"].strip()

    same = None
    m = re.search(r'"same_cluster"\s*:\s*(true|false)', text, re.I)
    if m:
        same = m.group(1).lower() == "true"
    reason = ""
    m = re.search(r'"reason"\s*:\s*"([^"]*)"', text)
    if m:
        reason = m.group(1)
    return {
        "model": "Qwen2.5-3B-Instruct Q4_K_M",
        "same_cluster": same,
        "reason": reason,
        "raw": text[:200],
        "sec": round(sec, 1),
        # 实测提示：该模型对语序敏感，可提示用户交换 A/B 复核
        "caveat": "参考意见，非裁决：该模型对语序敏感，可交换 A/B 再测一次",
    }


def judge(q1, q2, domain="education", use_llm=False):
    if not q1.strip() or not q2.strip():
        return {"error": "两个问题都不能为空"}
    if len(q1) > 200 or len(q2) > 200:
        return {"error": "问题过长，请各控制在 200 字以内"}

    jac = char_jaccard(q1, q2)
    # 槽位校验：先于模型分数计算，作为硬否决信号
    s1, s2 = extract_all(q1), extract_all(q2)
    slot_cmp = compare_slots(s1, s2)
    out = {
        "q1": q1, "q2": q2, "jaccard": round(jac, 3),
        "domain": domain, "models": {},
        "slots": {"q1": s1, "q2": s2, "compare": slot_cmp},
        # 实体对齐轨迹：原始实体 → 走了哪条路 → 归一成什么，供人工审核翻译
        "entity_trace": {"q1": trace_entities(s1["entities"]),
                         "q2": trace_entities(s2["entities"])},
    }
    probs = []
    for name, repo in MODELS:
        key = name.split()[0]
        s = score_one(repo, q1, q2)
        ref = REF[key][domain]
        p_pos = pct_rank(ref["pos"], s)
        p_neg = pct_rank(ref["neg"], s)
        xs, vals = CAL[(key, domain)]
        prob = isotonic_predict(s, xs, vals)  # 校准后的同类概率
        probs.append(prob)
        out["models"][name] = {
            "score": round(s, 4),
            "pct_pos": round(p_pos, 3),
            "pct_neg": round(p_neg, 3),
            "prob": round(prob, 3),
            "logit_type": "sigmoid" if get_model(repo)[2] else "softmax",
        }

    avg_prob = float(np.mean(probs))
    agree = (probs[0] >= 0.5) == (probs[1] >= 0.5)
    # 以 bge 的校准概率为主（实测 AUC 更高），WangA 仅作交叉验证
    bge_prob = probs[0]
    if bge_prob >= 0.75:
        verdict = "倾向同类"
    elif bge_prob <= 0.35:
        verdict = "倾向不同类"
    else:
        verdict = "不确定（灰区）"

    # 槽位硬否决：关键槽位（模态/意图）冲突时，覆盖模型结论。
    # 这正是架构文档 4.6 的设计——reranker 只看文本相似，
    # 分不清"视频 vs 文本对话"这类答案无法共用的槽位差异。
    soft_conflict = any(c["severity"] == "soft" for c in slot_cmp["conflicts"])
    if slot_cmp["hard_conflict"]:
        verdict = "不同类（槽位冲突）"
        out["overridden_by_slots"] = True
    else:
        out["overridden_by_slots"] = False
        # 软冲突（如实体不同）不足以否决，但必须让结论带疑问，
        # 否则用户只看横幅会当成确定结论——这正是截图中暴露的问题。
        if soft_conflict and verdict == "倾向同类":
            verdict = "倾向同类？实体存疑"
        out["soft_conflict"] = soft_conflict

    out["verdict"] = verdict
    out["avg_prob"] = round(avg_prob, 3)
    out["models_agree"] = agree

    # 3B 参考意见：只在勾选时调用（秒级延迟），且不改变上面的裁决
    if use_llm:
        try:
            ref = llm_judge(q1, q2)
            if ref["same_cluster"] is not None:
                pipeline_same = not verdict.startswith("不同类")
                ref["agrees_with_pipeline"] = ref["same_cluster"] == pipeline_same
            else:
                ref["agrees_with_pipeline"] = None
            out["llm"] = ref
        except Exception as e:
            out["llm"] = {"error": f"{type(e).__name__}: {e}"}
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            body = (BASE / "judge.html").read_bytes()
            self._send(200, body, "text/html; charset=utf-8")
        elif parsed.path == "/api/health":
            self._send(200, b'{"ok":true}', "application/json; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/judge":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            data = json.loads(raw)
        except Exception:
            self._send(400, b'{"error":"invalid json"}', "application/json; charset=utf-8")
            return
        q1 = data.get("q1", "")
        q2 = data.get("q2", "")
        domain = data.get("domain", "education")
        use_llm = bool(data.get("use_llm", False))
        if domain not in REF:
            domain = "education"
        try:
            result = judge(q1, q2, domain, use_llm=use_llm)
        except Exception as e:
            result = {"error": f"推理失败: {type(e).__name__}: {e}"}
        body = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self._send(200, body, "application/json; charset=utf-8")

    def log_message(self, fmt, *args):
        print("[http]", fmt % args, flush=True)


if __name__ == "__main__":
    print("=" * 60, flush=True)
    print("问题同类判定工具", flush=True)
    print(f"打开 http://{HOST}:{PORT} ", flush=True)
    print("=" * 60, flush=True)

    # 后台预热 3B 模型：不阻塞端口监听，但让第一次勾选"参考意见"不必等一分钟。
    # 加载失败不影响主链路（勾选时会再试一次并显示错误）。
    def _warm_llm():
        try:
            get_llm()
        except Exception as e:
            print(f"[warm] LLM 预热跳过: {type(e).__name__}: {e}", flush=True)

    import threading
    threading.Thread(target=_warm_llm, daemon=True).start()

    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
