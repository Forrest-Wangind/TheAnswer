# -*- coding: utf-8 -*-
"""CC-CEDICT 汉英词典反查：英文词 → 中文译名候选。

为什么需要它：opus-mt 这类句子级 MT 模型在"孤立单词"输入上极不可靠——
实测 weird→"发"、eerie→"尔里"、child→"儿 孩 儿"，多候选择码也救不回来
（5 个候选全是"发"的各种组合）。词典查表是确定性的，不会产生这种幻觉。

反查精度控制（关键）：
  只认"释义项里恰好只有一个实词"的条目。比如
    `古怪 古怪 [gu3 guai4] /weird/`            → weird 收录"古怪" ✅
    `一胎化 ... /one-child policy/`             → 含 child 但实词有 3 个，丢弃 ✅
  宁可漏，不可错：脏候选会让两个不相干的问题因共享一个泛词被判同类。
"""

import os
import re
import collections

CEDICT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cedict.txt")

_ENTRY = re.compile(r"^\S+\s+(\S+)\s+\[[^\]]*\]\s+/(.+)/\s*$")
# 释义里的功能词/占位词，出现时不改变"这个词就是译名"的判断
_FILLER = {
    "a", "an", "the", "to", "of", "be", "is", "are", "was", "were",
    "very", "sb", "sth", "s.o.", "s.t.", "somebody", "something", "one's",
}

_INDEX = None  # dict[str, set[str]] 英文词 -> 中文译名候选


def _normalize(gloss):
    """去掉括号注释（词性、领域标注），统一小写与空白。"""
    gloss = re.sub(r"\([^)]*\)", " ", gloss.lower())
    return re.sub(r"\s+", " ", gloss).strip()


def _load():
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    idx = collections.defaultdict(set)
    if not os.path.exists(CEDICT_PATH):
        _INDEX = {}
        return _INDEX
    with open(CEDICT_PATH, encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            m = _ENTRY.match(line)
            if not m:
                continue
            zh, gloss = m.group(1), m.group(2)
            for item in gloss.split("/"):
                tokens = _normalize(item).split()
                if not tokens or len(tokens) > 3:
                    continue
                content = [t for t in tokens if t not in _FILLER]
                if len(content) != 1:  # 释义含多个实词 → 不是该词的译名
                    continue
                idx[content[0]].add(zh)
    _INDEX = dict(idx)
    return _INDEX


def zh_candidates(en_word):
    """英文词 → 中文译名候选集合；词典未收录返回空集。"""
    return set(_load().get(en_word.lower(), ()))


def stats():
    idx = _load()
    return {"keys": len(idx), "entries": sum(len(v) for v in idx.values())}
