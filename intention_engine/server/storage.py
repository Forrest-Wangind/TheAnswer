# -*- coding: utf-8 -*-
"""本地 JSON 持久化：画像 / 会话 / 反馈。零依赖，原子写入。"""
import json
import uuid
import os
from datetime import datetime
from pathlib import Path

_DATA = Path(__file__).resolve().parent.parent / "data"
PROFILES_PATH = _DATA / "profiles.json"
SESSIONS_DIR = _DATA / "sessions"
FEEDBACK_DIR = _DATA / "feedback"
UPLOADS_DIR = _DATA / "uploads"


def _ensure():
    for d in (SESSIONS_DIR, FEEDBACK_DIR, UPLOADS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _write_atomic(path, obj):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------- 画像 ----------
def list_profiles():
    if not PROFILES_PATH.exists():
        return []
    try:
        with open(PROFILES_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_profile(profile):
    _ensure()
    profiles = list_profiles()
    pid = profile.get("profile_id") or f"p{uuid.uuid4().hex[:6]}"
    profile = dict(profile)
    profile["profile_id"] = pid
    profile["updated_at"] = datetime.now().isoformat(timespec="seconds")
    idx = next((i for i, p in enumerate(profiles) if p.get("profile_id") == pid), None)
    if idx is None:
        profiles.append(profile)
    else:
        profiles[idx] = profile
    _write_atomic(PROFILES_PATH, profiles)
    return profile


def get_profile(pid):
    return next((p for p in list_profiles() if p.get("profile_id") == pid), None)


def delete_profile(pid):
    """删除指定画像。返回是否删除成功（不存在则为 False）。"""
    profiles = list_profiles()
    remain = [p for p in profiles if p.get("profile_id") != pid]
    if len(remain) == len(profiles):
        return False
    _write_atomic(PROFILES_PATH, remain)
    return True


# ---------- 会话 ----------
def save_session(session):
    _ensure()
    sid = session.get("session_id") or f"s{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:4]}"
    session = dict(session)
    session["session_id"] = sid
    session.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))
    _write_atomic(SESSIONS_DIR / f"{sid}.json", session)
    return sid


def get_session(sid):
    _ensure()
    p = _session_path(sid)
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _session_path(sid):
    """把 session_id 限定为安全文件名，防止路径越界（如 ../../etc）。"""
    import re
    s = str(sid or "")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", s):
        raise ValueError("非法 session_id")
    return SESSIONS_DIR / f"{s}.json"


def _session_summary(s):
    """历史列表用的轻量摘要：只保留展示所需字段，截断长文本。"""
    intent = s.get("intent") or {}
    answer = str(s.get("answer") or "")
    concretized = str(intent.get("concretized") or "")
    def cut(t, n=160):
        return t if len(t) <= n else t[:n] + "…"
    ev = intent.get("evidence") or {}
    gd = s.get("language_decision") or {}
    det = intent.get("detected") or {}
    return {
        "session_id": s.get("session_id"),
        "created_at": s.get("created_at"),
        "question": s.get("question"),
        "route": s.get("route"),
        "profile_id": s.get("profile_id"),
        "domain": det.get("domain_from_text") or s.get("domain") or "通用",
        "answer_language": gd.get("language") or s.get("answer_language") or "bilingual",
        "downgraded": bool(gd.get("downgraded")),
        "card_id": ev.get("matched_card_id") or s.get("card_id"),
        "has_image": bool(s.get("image")),
        "concretized_preview": cut(concretized),
        "answer_preview": cut(answer),
        "intent_skipped": bool(intent.get("skipped")),
    }


def list_sessions(limit=None):
    """按创建时间倒序列出会话摘要。limit 为 None 时返回全部。"""
    _ensure()
    items = []
    for p in SESSIONS_DIR.glob("*.json"):
        try:
            with open(p, "r", encoding="utf-8") as f:
                items.append(json.load(f))
        except Exception:
            continue
    items.sort(key=lambda s: str(s.get("created_at") or ""), reverse=True)
    if limit:
        items = items[:limit]
    return [_session_summary(s) for s in items]


def delete_session(sid):
    """删除指定会话。返回是否删除成功（不存在则为 False）。"""
    _ensure()
    p = _session_path(sid)
    if not p.exists():
        return False
    p.unlink()
    return True


def clear_sessions():
    """清空全部会话，返回删除条数。"""
    _ensure()
    n = 0
    for p in SESSIONS_DIR.glob("*.json"):
        try:
            p.unlink()
            n += 1
        except Exception:
            pass
    return n


# ---------- 反馈 ----------
def save_feedback(fb):
    _ensure()
    fb = dict(fb)
    sid = fb.get("session_id")
    fb["created_at"] = datetime.now().isoformat(timespec="seconds")
    fid = f"fb{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:4]}"
    _write_atomic(FEEDBACK_DIR / f"{fid}.json", fb)
    # 关联回会话
    if sid:
        sess = get_session(sid)
        if sess:
            sess.setdefault("feedbacks", []).append(fb)
            _write_atomic(SESSIONS_DIR / f"{sid}.json", sess)
    return fid


# ---------- 图片上传 ----------
def save_upload(data_bytes, ext=".jpg"):
    _ensure()
    name = f"img{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:4]}{ext}"
    (UPLOADS_DIR / name).write_bytes(data_bytes)
    return name
