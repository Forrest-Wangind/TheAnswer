"""用同一套 12 个案例跑现有确定性判定链，与 3B 模型对照。

不经过 HTTP，直接调用 web_app.judge，避免服务未启动导致空跑。
verdict → 布尔映射：含"不同类"→ False；其余（同类/倾向同类/?存疑/灰区）→ True。
灰区单独统计，因为它既不是同类也不是不同类。
"""
import json
import sys
import time

from web_app import judge

CASES = [
    ("weird vs 诡异", "使用weird生成一段英文视频便于孩子学习这个单词",
     "使用诡异生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("happy vs 开心", "使用happy生成一段英文视频便于孩子学习这个单词",
     "使用开心生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("prince vs 王子", "使用prince生成一段英文视频便于孩子学习这个单词",
     "使用王子生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", True),
    ("prince vs king/queen", "使用prince生成一段视频便于孩子理解这个单词的意思",
     "使用king, queen生成一段通俗易懂的影像便于孩子理解这些单词的含义", False),
    ("princess vs 王子", "使用princess生成一段英文视频便于孩子学习这个单词",
     "使用王子生成一段通俗易懂的英文视频便于孩子理解这个单词的含义", False),
    ("prince vs 国王", "使用prince生成一段视频", "使用国王生成一段视频", False),
    ("he/she vs 第三人称代词", "使用he、she生成一段视频便于孩子区分这些单词",
     "使用英文第三人称代词生成一段通俗易懂的视频便于孩子理解这些单词的含义", True),
    ("考试怕 vs 考试焦虑", "孩子怕考试怎么办", "小孩考试焦虑怎么缓解", True),
    ("虚拟语气 讲 vs 练习", "虚拟语气怎么讲", "虚拟语气练习题", False),
    ("模态替换 视频 vs 文本", "使用weird生成一段视频", "使用weird生成一段文本对话", False),
    ("番茄 vs 西红柿", "番茄炒蛋怎么做", "西红柿炒鸡蛋的做法", True),
    ("同词不同义 bank", "bank是什么意思", "河岸的英文怎么说", False),
]

ok = 0
grey = 0
rows = []
for name, q1, q2, want in CASES:
    t0 = time.time()
    r = judge(q1, q2)
    dt = time.time() - t0
    if "error" in r:
        print(f"[ERR ] {name}: {r['error']}", flush=True)
        continue
    v = r["verdict"]
    is_grey = "灰区" in v
    got = False if "不同类" in v else True
    hit = (got == want) and not is_grey
    ok += hit
    grey += is_grey
    conf = [(c["slot"], c["severity"]) for c in r["slots"]["compare"]["conflicts"]]
    rows.append({"case": name, "want": want, "verdict": v, "ok": bool(hit),
                 "sec": round(dt, 2), "conflicts": conf})
    flag = "OK  " if hit else ("GREY" if is_grey else "FAIL")
    print(f"[{flag}] {name:24s} 期望={want} 判定={v}  p={r['avg_prob']}  {dt:.2f}s  {conf}", flush=True)

total = len(CASES)
print(f"\n准确率 {ok}/{total} = {ok/total:.1%}   灰区 {grey}")
json.dump(rows, open("data/pipeline_bench.json", "w"), ensure_ascii=False, indent=1)
