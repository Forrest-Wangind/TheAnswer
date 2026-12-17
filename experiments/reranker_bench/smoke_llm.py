"""最小冒烟测试：确认 3B 量化模型能加载并返回 JSON。"""
import glob
import time

from llama_cpp import Llama

path = glob.glob("models/*.gguf")[0]
print("model:", path, flush=True)

t0 = time.time()
llm = Llama(model_path=path, n_ctx=1024, n_threads=4, verbose=False)
print(f"load {time.time() - t0:.1f}s", flush=True)

t0 = time.time()
out = llm.create_chat_completion(
    messages=[{"role": "user", "content": '只输出JSON：{"ok":true} 表示你在线'}],
    max_tokens=32,
    temperature=0,
)
print("raw:", out["choices"][0]["message"]["content"].strip(), flush=True)
print(f"infer {time.time() - t0:.1f}s", flush=True)
print("usage:", out["usage"], flush=True)
