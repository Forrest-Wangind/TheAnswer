"""诊断 3B 的三个错误，区分"模型不懂"与"prompt 没引导出来"。

四组探针：
  A. few-shot 里完全相同的那一对，原文复现 → 若仍判错，说明它没在照例子学
  B. 纯词义问答 → 检验模型是否真的知道 weird=诡异、happy=开心
  C. 交换语序（中文在前）→ 排除位置偏差
  D. 强制先输出实体再判定 → 看结构化推理能否救回
"""
import glob
import re
import time

from llama_cpp import Llama

llm = Llama(model_path=glob.glob("models/*.gguf")[0], n_ctx=2048, n_threads=4, verbose=False)

SYSTEM = """你是问题聚类判定器。判断 Q1 与 Q2 是否属于同一问题簇。
判据不是文本相似度，而是：回答 Q1 的答案能否直接用于 Q2。
三类关系必须区分：
- 等价：同义改写、中英对照、实例与上位概念 → same_cluster = true
- 并列：两个不同的具体对象 → same_cluster = false
- 相近但不等价：语义相邻的不同概念 → same_cluster = false
只输出 JSON：{"same_cluster": true 或 false, "reason": "不超过20字"}"""

FEWSHOT = [
    ("孩子怕考试怎么办", "小孩考试焦虑怎么缓解", '{"same_cluster": true, "reason": "同义改写，答案可共用"}'),
    ("使用he、she生成视频讲代词", "用英文第三人称代词做视频", '{"same_cluster": true, "reason": "he/she 是实例"}'),
    ("用prince生成一段视频", "用king、queen生成一段视频", '{"same_cluster": false, "reason": "并列的不同词"}'),
]

STRUCT_SYSTEM = """你是问题聚类判定器。严格按三步推理，最后输出 JSON。
步骤1：分别列出 Q1、Q2 的核心实体（要教的那个词/对象）。中英文需先转成同一语言再比。
步骤2：判断两个核心实体是否指向同一概念（同义/中英对照/实例与上位算同一；并列的不同对象算不同）。
步骤3：只有核心实体指向同一概念且输出形式一致时，same_cluster 才为 true。
输出格式：
{"entities": {"q1": "", "q2": ""}, "same_concept": true/false, "same_cluster": true/false}"""


def msgs_std(q1, q2, system=SYSTEM, fewshot=FEWSHOT):
    m = [{"role": "system", "content": system}]
    for a, b, ans in fewshot:
        m.append({"role": "user", "content": f"Q1: {a}\nQ2: {b}"})
        m.append({"role": "assistant", "content": ans})
    m.append({"role": "user", "content": f"Q1: {q1}\nQ2: {q2}"})
    return m


def ask(messages, max_tokens=100):
    t0 = time.time()
    out = llm.create_chat_completion(messages=messages, temperature=0, max_tokens=max_tokens)
    return out["choices"][0]["message"]["content"].strip(), time.time() - t0


def verdict(text):
    m = re.search(r'"same_cluster"\s*:\s*(true|false)', text, re.I)
    return None if not m else m.group(1).lower() == "true"


def show(tag, q1, q2, text, dt, want=None):
    v = verdict(text)
    mark = "" if want is None else ("  OK" if v == want else "  FAIL")
    print(f"[{tag}]{mark}  {dt:.1f}s\n    Q1={q1}\n    Q2={q2}\n    -> {text[:160]}\n", flush=True)


print("=== A. few-shot 原文复现（这一对就写在例子第 3 条里） ===", flush=True)
for q1, q2 in [("用prince生成一段视频", "用king、queen生成一段视频")]:
    t, dt = ask(msgs_std(q1, q2))
    show("A", q1, q2, t, dt, want=False)

print("=== B. 纯词义问答（模型到底知不知道） ===", flush=True)
for q in ["weird 的中文意思是什么？只答一个最常用的中文词",
          "happy 的中文意思是什么？只答一个最常用的中文词",
          "诡异 对应的英文单词是什么？只答一个"]:
    t, dt = ask([{"role": "user", "content": q}], max_tokens=24)
    print(f"[B] {q}\n    -> {t[:80]}  ({dt:.1f}s)\n", flush=True)

print("=== C. 交换语序（中文在前） ===", flush=True)
for q1, q2, want in [("使用诡异生成一段英文视频便于孩子学习这个单词",
                      "使用weird生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
                     ("使用开心生成一段英文视频便于孩子学习这个单词",
                      "使用happy生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True)]:
    t, dt = ask(msgs_std(q1, q2))
    show("C", q1, q2, t, dt, want)

print("=== D. 强制先出实体再判定（无 few-shot） ===", flush=True)
for q1, q2, want in [("使用weird生成一段英文视频便于孩子学习这个单词",
                      "使用诡异生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
                     ("使用happy生成一段英文视频便于孩子学习这个单词",
                      "使用开心生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
                     ("使用prince生成一段视频便于孩子理解这个单词的意思",
                      "使用king, queen生成一段通俗易懂的影像便于孩子理解这些单词的含义", False)]:
    t, dt = ask(msgs_std(q1, q2, system=STRUCT_SYSTEM, fewshot=[]))
    show("D", q1, q2, t, dt, want)
