"""验证后端新增字段：entity_trace 与 llm 参考意见。"""
import json

from web_app import judge

q1 = "使用weird生成一段英文视频便于孩子学习这个单词"
q2 = "使用诡异生成一段通俗易懂的英文视频便于孩子理解这个单词的含义"

print("=== 不调 3B（默认路径，应 <1s） ===", flush=True)
r = judge(q1, q2)
print("verdict:", r["verdict"])
print("entity_trace q1:", json.dumps(r["entity_trace"]["q1"], ensure_ascii=False))
print("entity_trace q2:", json.dumps(r["entity_trace"]["q2"], ensure_ascii=False))
print("entities_norm:", r["slots"]["compare"]["entities_norm"])
print("has llm key:", "llm" in r)

print("\n=== 调 3B（勾选路径） ===", flush=True)
r2 = judge(q1, q2, use_llm=True)
print("verdict:", r2["verdict"])
print("llm:", json.dumps(r2.get("llm"), ensure_ascii=False))
