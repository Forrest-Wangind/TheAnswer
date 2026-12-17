#!/usr/bin/env python3
"""构建评测集：LCQMC 同分布样本 + 自建教育场景域内样本。"""
import glob
import json
import random
from pathlib import Path

import pyarrow.parquet as pq

random.seed(42)
BASE = Path(__file__).parent
DATA = BASE / "data"


def load_split(name):
    p = glob.glob(str(DATA / f"{name}-*.parquet"))[0]
    return pq.read_table(p).to_pydict()


def main():
    test = load_split("test")
    cols = list(test.keys())
    print("test columns:", cols, "rows:", len(test[cols[0]]))

    c1 = "sentence1" if "sentence1" in cols else cols[0]
    c2 = "sentence2" if "sentence2" in cols else cols[1]
    lab = "label" if "label" in cols else cols[-1]

    pos_rows = [(test[c1][i], test[c2][i]) for i in range(len(test[lab])) if test[lab][i] == 1]
    neg_rows = [(test[c1][i], test[c2][i]) for i in range(len(test[lab])) if test[lab][i] == 0]
    print(f"LCQMC test: pos={len(pos_rows)} neg={len(neg_rows)}")

    # 同分布评测集：150 正 + 150 负 = 300 对
    n_pos, n_neg = 150, 150
    pos_pick = random.sample(pos_rows, min(n_pos, len(pos_rows)))
    neg_pick = random.sample(neg_rows, min(n_neg, len(neg_rows)))

    eval_pairs = []
    for i, (a, b) in enumerate(pos_pick):
        eval_pairs.append({"id": f"lcq_p{i}", "q1": str(a), "q2": str(b),
                           "label": 1, "domain": "lcqmc", "source": "test"})
    for i, (a, b) in enumerate(neg_pick):
        eval_pairs.append({"id": f"lcq_n{i}", "q1": str(a), "q2": str(b),
                           "label": 0, "domain": "lcqmc", "source": "test"})

    # 自建教育场景域内样本（意图归并视角）：正例=同意图不同问法，负例=文本像但意图不同
    domain_pairs = [
        # ---- 正例：同意图，不同问法 ----
        ("孩子he/she总搞混怎么教", "娃老把his说成her怎么办", 1),
        ("孩子he/she总搞混怎么教", "第三人称代词分不清怎么讲", 1),
        ("虚拟语气怎么给孩子讲明白", "初二虚拟语气怎么给孩子解释", 1),
        ("虚拟语气怎么给孩子讲明白", "小孩听不懂虚拟语气怎么教", 1),
        ("米汤能不能代替奶粉", "婴儿喝米汤好不好", 1),
        ("孩子发烧要不要捂汗", "宝宝发烧该不该盖被子", 1),
        ("一岁内能不能加盐", "宝宝一岁以下可以吃盐吗", 1),
        ("孩子写作业磨蹭怎么办", "小学生做作业太慢怎么改善", 1),
        ("英语单词记不住怎么办", "孩子背单词老是忘怎么解决", 1),
        ("怎么教孩子拼音", "小孩学拼音有什么好方法", 1),
        ("孩子怕生人怎么办", "宝宝见人就躲怎么引导", 1),
        ("pulling my leg什么意思", "pull one's leg是啥意思", 1),
        ("怎么让孩子爱上阅读", "孩子不爱看书怎么培养兴趣", 1),
        ("孩子吃饭挑食怎么办", "小孩偏食不吃蔬菜怎么纠正", 1),
        ("英语时态总搞混怎么教", "孩子分不清时态有什么办法", 1),
        ("孩子不敢举手发言怎么办", "小孩上课不敢回答问题怎么鼓励", 1),
        ("怎么给孩子讲分数概念", "孩子不理解分数怎么教", 1),
        ("宝宝晚上不睡觉怎么办", "婴儿熬夜不肯睡怎么调整", 1),
        ("孩子总丢三落四怎么改善", "小孩粗心忘东西怎么培养习惯", 1),
        ("怎么教孩子时间管理", "孩子不会安排时间怎么引导", 1),
        ("英语发音不标准怎么纠正", "孩子读音不准怎么练", 1),
        ("孩子一写字就喊累怎么办", "小孩写字手酸怎么解决", 1),
        ("怎么跟孩子讲道理", "孩子不听讲怎么沟通", 1),
        ("孩子注意力不集中怎么办", "小孩上课走神怎么训练", 1),
        ("小学英语怎么启蒙", "孩子刚开始学英语怎么引导", 1),
        ("孩子问十万个怎么回答", "小孩总问为什么怎么应对", 1),
        ("怎么培养孩子独立性", "孩子太依赖大人怎么办", 1),
        ("孩子怕考试怎么办", "小孩考试焦虑怎么缓解", 1),
        ("怎么教孩子数数", "小孩数字概念怎么建立", 1),
        ("孩子不愿意分享玩具怎么办", "小孩独占玩具怎么引导", 1),
        # ---- 负例：文本相似但意图不同 ----
        ("he和she的区别是什么", "孩子he/she总搞混怎么教", 0),
        ("虚拟语气怎么讲", "虚拟语气练习题", 0),
        ("虚拟语气练习题在哪里", "虚拟语气怎么给孩子讲明白", 0),
        ("米汤怎么煮", "米汤能不能代替奶粉", 0),
        ("发烧多少度算高烧", "孩子发烧要不要捂汗", 0),
        ("盐的营养成分", "一岁内能不能加盐", 0),
        ("写作业用什么笔好", "孩子写作业磨蹭怎么办", 0),
        ("英语单词有多少个", "英语单词记不住怎么办", 0),
        ("拼音怎么读", "怎么教孩子拼音", 0),
        ("孩子怕生人是因为什么", "孩子怕生人怎么办", 0),
        ("pull的意思是", "pulling my leg什么意思", 0),
        ("阅读的好处有哪些", "怎么让孩子爱上阅读", 0),
        ("挑食和偏食的区别", "孩子吃饭挑食怎么办", 0),
        ("英语时态有几种", "英语时态总搞混怎么教", 0),
        ("举手发言的礼仪", "孩子不敢举手发言怎么办", 0),
        ("分数的由来", "怎么给孩子讲分数概念", 0),
        ("晚上不睡觉的原因", "宝宝晚上不睡觉怎么办", 0),
        ("丢三落四是成语吗", "孩子总丢三落四怎么改善", 0),
        ("时间管理软件推荐", "怎么教孩子时间管理", 0),
        ("英语发音规则", "英语发音不标准怎么纠正", 0),
        ("写字姿势怎么正确", "孩子一写字就喊累怎么办", 0),
        ("跟孩子讲道理有用吗", "怎么跟孩子讲道理", 0),
        ("注意力和专注力区别", "孩子注意力不集中怎么办", 0),
        ("小学英语教材版本", "小学英语怎么启蒙", 0),
        ("十万个为什么是什么书", "孩子问十万个怎么回答", 0),
        ("独立性和依赖的区别", "怎么培养孩子独立性", 0),
        ("考试焦虑的心理原因", "孩子怕考试怎么办", 0),
        ("数数和计数区别", "怎么教孩子数数", 0),
        ("分享玩具的意义", "孩子不愿意分享玩具怎么办", 0),
        ("怎么教孩子学英语", "孩子刚开始学英语怎么引导", 0),
    ]
    for i, (q1, q2, label) in enumerate(domain_pairs):
        eval_pairs.append({"id": f"dom_{i:03d}", "q1": q1, "q2": q2,
                           "label": label, "domain": "education", "source": "handcraft"})

    out = DATA / "eval_pairs.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for p in eval_pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    lcqmc = [p for p in eval_pairs if p["domain"] == "lcqmc"]
    edu = [p for p in eval_pairs if p["domain"] == "education"]
    print(f"\n写入 {out}")
    print(f"LCQMC 同分布: {len(lcqmc)} 对 (pos={sum(p['label'] for p in lcqmc)}, neg={sum(1-p['label'] for p in lcqmc)})")
    print(f"教育域内:     {len(edu)} 对 (pos={sum(p['label'] for p in edu)}, neg={sum(1-p['label'] for p in edu)})")


if __name__ == "__main__":
    main()
