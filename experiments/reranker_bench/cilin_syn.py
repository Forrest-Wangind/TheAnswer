# -*- coding: utf-8 -*-
"""《同义词词林》(哈工大扩展版) 查询层。

数据格式：每行 `<编码><标记> <词1> <词2> ...`
  - 编码：五级层次码，如 Aa01A01
  - 标记：= 同义（可互换）、# 同类（同一上位类别，不可互换）、@ 相关
本模块只把标记 '=' 的簇当作"等价"，'#'/'@' 一律不合并——这是刻意的保守选择：
误合并会让两份不同的答案共用一个簇，代价远大于漏合并。

设计要点：
  - 一个词可能有多个义项（属于多个同义簇），因此实体 → 若干"同义簇键"。
  - 比较时不选代表词，而是让每个词展开成 {自身, "§编码"...} 后取交集：
    只要两词落在同一 '=' 簇，交集必然非空。这样多义词不会被粗暴压成单键，
    也不会因为"代表词"选得不同而漏判。
"""

import os
import re

CILIN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cilin.txt")

_WORD2CLUSTERS = None  # dict[str, set[str]] 词 -> 同义簇编码集合


def _load():
    """解析词林，构建 词 → 同义簇编码集合 的倒排索引。"""
    global _WORD2CLUSTERS
    if _WORD2CLUSTERS is not None:
        return _WORD2CLUSTERS
    idx = {}
    if not os.path.exists(CILIN_PATH):
        _WORD2CLUSTERS = idx
        return idx
    with open(CILIN_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or " " not in line:
                continue
            head, _, rest = line.partition(" ")
            code, marker = head[:-1], head[-1]
            if marker != "=":  # 只收同义簇
                continue
            for w in rest.split():
                idx.setdefault(w, set()).add(code)
    _WORD2CLUSTERS = idx
    return idx


def cluster_keys(word):
    """返回该词的同义簇键集合，形如 {'§Aa01A01'}；未收录返回空集。"""
    return {"§" + c for c in _load().get(word, ())}


def has(word):
    """词林是否收录该词（用于决定要不要退回手写兜底表）。"""
    return word in _load()


def synonyms_of(word):
    """返回与该词同簇的全部词（含自身），用于排查与展示。"""
    idx = _load()
    codes = idx.get(word)
    if not codes:
        return {word}
    out = {word}
    for w, cs in idx.items():
        if cs & codes:
            out.add(w)
    return out


def same(a, b):
    """两词是否属于同一同义簇（严格 '=' 关系）。"""
    if not (re.fullmatch(r"[\u4e00-\u9fff]+", a) and re.fullmatch(r"[\u4e00-\u9fff]+", b)):
        return False
    ca, cb = _load().get(a), _load().get(b)
    return bool(ca and cb and (ca & cb))


def stats():
    idx = _load()
    return {"words": len(idx), "clusters": len({c for cs in idx.values() for c in cs})}
