# -*- coding: utf-8 -*-
"""意图具象化引擎 · 本地 HTTP 服务（仅 Python 标准库）。

启动： python3 run.py   （默认 http://127.0.0.1:8849）
"""
import json
import sys
import base64
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from . import profiles as prof
from . import seed_library, engine, backends, storage, card_store, card_generator, card_lab

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def _apply_delivery_language(intent, question, enriched, lang_decision=None):
    """全英文模式：把具象化意图改写成纯英文交付提示词，供外部视频/图片 AI 直接使用。

    双语模式保持原样。改写后会做汉字检测；不通过则由 backends 回退确定性英文模板（不抛错）。
    lang_decision: 学科门控结果；非英语学科即便画像设 english 也已回落到 bilingual。
    """
    lang = (lang_decision or {}).get("language", (enriched or {}).get("answer_language", "bilingual"))
    if lang == "english" and not intent.get("skipped"):
        res = backends.build_english_delivery_prompt(intent, question=question, enriched=enriched)
        intent["concretized_zh"] = intent.get("concretized")
        intent["concretized"] = res["prompt"]
        intent["delivery_language"] = "english"
        intent["delivery_meta"] = {
            "method": res.get("method"),
            "has_cjk": res.get("has_cjk"),
            "attempts": res.get("attempts"),
        }
        if res.get("warning"):
            intent["warnings"] = list(intent.get("warnings") or []) + [res["warning"]]
    else:
        intent["delivery_language"] = lang
    return intent


class Handler(BaseHTTPRequestHandler):
    server_version = "IntentEngine/0.1"

    # ---------- 基础设施 ----------
    def _send(self, code, obj=None, content_type="application/json; charset=utf-8"):
        body = b""
        if obj is not None:
            if isinstance(obj, bytes):
                body = obj
            elif isinstance(obj, str):
                body = obj.encode("utf-8")
            else:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json_body(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            return {"__error__": f"请求体解析失败: {e}"}

    def _err(self, code, stage, kind, msg):
        self._send(code, {"ok": False, "error": msg, "stage": stage, "kind": kind})

    def do_OPTIONS(self):
        self._send(204)

    def log_message(self, fmt, *args):
        print("[http]", fmt % args, flush=True)

    # ---------- 静态文件 ----------
    def _serve_static(self, path):
        rel = path.lstrip("/") or "index.html"
        # 兼容 /web/app.js 与 /app.js 两种引用方式
        if rel.startswith("web/"):
            rel = rel[len("web/"):]
        target = (WEB / rel).resolve()
        if WEB.resolve() not in target.parents and target != WEB.resolve():
            return self._err(403, "static", "forbidden", "路径越界")
        if not target.exists() or not target.is_file():
            return self._err(404, "static", "not_found", "文件不存在")
        ext = target.suffix.lower()
        ctype = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
                 ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}.get(ext, "application/octet-stream")
        self._send(200, target.read_bytes(), content_type=ctype)

    # ---------- 路由 ----------
    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/" or p.startswith("/web") or p.endswith((".html", ".css", ".js")):
            return self._serve_static(p)
        if p == "/api/health":
            cfg = backends.public_config()
            return self._send(200, {
                "ok": True,
                "backend": cfg.get("backend"),
                "token_configured": cfg.get("token_configured"),
                "model": cfg.get("model"),
                "service": "intent-engine",
            })
        if p == "/api/config":
            return self._send(200, backends.public_config())
        if p == "/api/profiles":
            return self._send(200, storage.list_profiles())
        if p == "/api/seed-cards":
            cards, meta = seed_library.load_cards()
            brief = [{"card_id": c["card_id"], "word": c["word"], "word_zh": c["word_zh"],
                      "domain": c["domain"], "hook_one_liner": c["hook_one_liner"],
                      "age_band": c["age_band"]} for c in cards]
            return self._send(200, {"meta": meta, "cards": brief})
        if p == "/api/cards":
            # 动态卡片库：状态 + 卡片列表（含关联信息）
            return self._send(200, {"ok": True, "stats": card_store.stats(), "cards": card_store.all_cards()})
        if p == "/api/card/detail":
            # 统一卡片详情：source=library(入库) | staging(未入库暂存)
            try:
                q = parse_qs(u.query)
                source = (q.get("source", ["library"])[0] or "library")
                cid = q.get("id", [""])[0]
                if not cid:
                    return self._err(400, "card", "invalid", "缺少 id")
                if source == "staging":
                    card = card_lab.get_staged_card(cid)
                else:
                    card = next((c for c in card_store.all_cards() if c.get("card_id") == cid), None)
                if not card:
                    return self._err(404, "card", "not_found", f"卡片 {cid} 不存在（source={source}）")
                return self._send(200, {"ok": True, "source": source, "card": card})
            except Exception as e:
                return self._err(500, "card", "unknown", str(e))

        # ---- 卡片实验台 (card lab) ----
        if p == "/api/lab/training-set":
            items = card_lab.load_training_set()
            if not items:
                items = card_lab.build_training_set()
                card_lab.save_training_set(items)
            return self._send(200, {"ok": True, "items": items, "count": len(items)})
        if p == "/api/lab/labels":
            return self._send(200, {"ok": True, **card_lab.load_labels()})
        if p == "/api/lab/staging":
            return self._send(200, {"ok": True, "overview": card_lab.staging_overview(),
                                    "cards": card_lab.staged_cards()})

        # ---- 具象化意图历史 ----
        if p == "/api/sessions":
            try:
                q = parse_qs(u.query)
                limit = int(q.get("limit", [0])[0]) or None
                items = storage.list_sessions(limit=limit)
                return self._send(200, {"ok": True, "count": len(items), "sessions": items})
            except Exception as e:
                return self._err(500, "sessions", "unknown", str(e))
        if p.startswith("/api/sessions/"):
            try:
                sid = p[len("/api/sessions/"):]
                sess = storage.get_session(sid)
                if not sess:
                    return self._err(404, "sessions", "not_found", f"会话 {sid} 不存在")
                return self._send(200, {"ok": True, "session": sess})
            except ValueError as e:
                return self._err(400, "sessions", "invalid", str(e))
            except Exception as e:
                return self._err(500, "sessions", "unknown", str(e))
        return self._err(404, "router", "not_found", f"未知路径 {p}")

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        body = self._json_body()
        if "__error__" in body:
            return self._err(400, "request", "invalid", body["__error__"])

        if p == "/api/config":
            try:
                cfg = backends.save_config(body)
                return self._send(200, cfg)
            except Exception as e:
                return self._err(500, "config", "unknown", str(e))

        if p == "/api/profiles":
            try:
                raw = body.get("profile", body)
                enriched = prof.enrich(raw)
                saved = storage.save_profile({**raw, "enriched": enriched})
                return self._send(200, {"ok": True, "profile": saved, "enriched": enriched})
            except Exception as e:
                return self._err(500, "profiles", "unknown", str(e))

        if p == "/api/profiles/delete":
            try:
                pid = (body.get("profile_id") or "").strip()
                if not pid:
                    return self._err(400, "profiles", "invalid", "缺少 profile_id")
                deleted = storage.delete_profile(pid)
                if not deleted:
                    return self._err(404, "profiles", "not_found", f"画像 {pid} 不存在")
                return self._send(200, {"ok": True, "deleted": pid, "count": len(storage.list_profiles())})
            except Exception as e:
                return self._err(500, "profiles", "unknown", str(e))

        if p == "/api/ask":
            try:
                question = body.get("question", "")
                profile = None
                pid = body.get("profile_id")
                if pid:
                    profile = storage.get_profile(pid)
                    if not profile:
                        return self._err(404, "ask", "not_found", f"画像 {pid} 不存在")
                elif body.get("profile"):
                    profile = body["profile"]
                if not profile:
                    return self._err(400, "ask", "invalid", "缺少 profile_id 或 profile")

                enriched = prof.enrich(profile)
                detected, _ = engine.parse(question, enriched)
                # 学科门控：全英语只对英语类问题生效，其他学科自动回落中英结合
                lang_decision = prof.effective_answer_language(enriched, question, detected)
                answer_language = lang_decision["language"]
                runtime_enriched = {**enriched, "answer_language": answer_language}

                # 图片附件（base64 data URL 或纯 base64）
                image_name = None
                img = body.get("image")
                if img:
                    try:
                        b64 = img.split(",", 1)[1] if "," in img else img
                        image_name = storage.save_upload(base64.b64decode(b64))
                    except Exception:
                        image_name = None

                backend = backends.get_backend()

                # 闲聊：不具象化、不生成卡片
                if not detected["is_task"]:
                    intent = engine.concretize(question, enriched)
                    answer = backend.generate(intent, question=question, enriched=runtime_enriched)
                    return self._send(200, {"ok": True, "intent": intent, "answer": answer,
                                            "session_id": None, "backend": backend.name, "route": "skip",
                                            "answer_language": answer_language,
                                            "language_decision": lang_decision})

                domain = detected.get("domain_from_text") or enriched.get("domain") or "通用"
                audience_band = (enriched.get("audience") or {}).get("age_band")
                word = detected.get("target_word") or detected.get("target_text")

                # —— 路线A：库内复用（后期卡片库丰富后）——
                best, evidence = card_store.pick_best(word=word, domain=domain, age_band=audience_band)
                if best:
                    best = dict(best)
                    best["match_reason"] = evidence["match_reason"]
                    best["stage"] = "warm"
                    intent = engine.concretize(question, enriched, card=best, card_source="library")
                    _apply_delivery_language(intent, question, enriched, lang_decision)
                    answer = backend.generate(intent, question=question, enriched=runtime_enriched)
                    card_store.mark_used(best.get("card_id"))  # 记录复用次数（确认态不变）
                    sid = storage.save_session({
                        "question": question, "profile_id": profile.get("profile_id"),
                        "intent": intent, "answer": answer, "backend": backend.name,
                        "image": image_name, "route": "library",
                        "domain": domain, "answer_language": answer_language,
                        "language_decision": lang_decision,
                    })
                    return self._send(200, {"ok": True, "intent": intent, "answer": answer,
                                            "session_id": sid, "backend": backend.name, "route": "library",
                                            "answer_language": answer_language,
                                            "language_decision": lang_decision})

                # —— 路线B：冷启动 AI 生成候选卡 + 置信度分流 ——
                cfg = backends.load_config()
                force_mock = bool(body.get("force_mock")) or (cfg.get("backend") == "mock")
                gen = card_generator.get_generator(cfg, force_mock=force_mock)
                gen_result = gen.generate(enriched, question, detected=detected)
                cards = gen_result["cards"]
                decision = gen_result["decision"]
                assessment = gen_result.get("assessment") or ""

                if decision["mode"] == "auto":
                    card = dict(decision["card"])
                    card["stage"] = "cold"
                    saved, _ = card_store.add_card(
                        card, profile=profile, question=question,
                        source="ai", confirmed=True, confidence=card.get("confidence"),
                    )
                    saved["stage"] = "cold"
                    saved["match_reason"] = f"AI 生成自动采纳（置信度 {card.get('confidence'):.2f} ≥ {decision['threshold']}）"
                    intent = engine.concretize(question, enriched, card=saved, card_source="ai_auto")
                    intent["warnings"] = list(intent.get("warnings") or []) + list(gen_result.get("warnings") or [])
                    _apply_delivery_language(intent, question, enriched, lang_decision)
                    answer = backend.generate(intent, question=question, enriched=runtime_enriched)
                    sid = storage.save_session({
                        "question": question, "profile_id": profile.get("profile_id"),
                        "intent": intent, "answer": answer, "backend": backend.name,
                        "image": image_name, "route": "ai_auto", "card_id": saved.get("card_id"),
                        "assessment": assessment, "domain": domain,
                        "answer_language": answer_language, "language_decision": lang_decision,
                    })
                    return self._send(200, {"ok": True, "intent": intent, "answer": answer,
                                            "session_id": sid, "backend": backend.name,
                                            "route": "ai_auto", "assessment": assessment,
                                            "answer_language": answer_language,
                                            "language_decision": lang_decision})

                if decision["mode"] == "select":
                    # 低置信度：不直接生成答案，展示 top5 让用户选；暂存上下文到待确认会话
                    pending = storage.save_session({
                        "kind": "pending_selection", "question": question,
                        "profile_id": profile.get("profile_id"), "profile": profile,  # 保存完整画像，支持内联画像场景
                        "image": image_name, "candidates": cards, "decision": decision,
                        "assessment": assessment,
                    })
                    return self._send(200, {
                        "ok": True, "route": "select", "need_selection": True,
                        "pending_id": pending, "question": question,
                        "candidates": [card_store.brief(c) for c in cards],
                        "decision": decision, "warnings": gen_result.get("warnings") or [],
                        "detected": detected, "assessment": assessment,
                        "answer_language": answer_language,
                        "language_decision": lang_decision,
                    })

                # decision mode == none：AI 没返回可用卡片 → 规则兜底，不静默失败
                intent = engine.concretize(question, enriched)
                intent["warnings"] = list(intent.get("warnings") or []) + list(gen_result.get("warnings") or []) + ["AI 未返回可用卡片，已用规则兜底。"]
                _apply_delivery_language(intent, question, enriched, lang_decision)
                answer = backend.generate(intent, question=question, enriched=runtime_enriched)
                sid = storage.save_session({
                    "question": question, "profile_id": profile.get("profile_id"),
                    "intent": intent, "answer": answer, "backend": backend.name,
                    "image": image_name, "route": "fallback", "assessment": assessment,
                    "domain": domain, "answer_language": answer_language,
                    "language_decision": lang_decision,
                })
                return self._send(200, {"ok": True, "intent": intent, "answer": answer,
                                        "session_id": sid, "backend": backend.name,
                                        "route": "fallback", "assessment": assessment,
                                        "answer_language": answer_language,
                                        "language_decision": lang_decision})
            except RuntimeError as e:
                return self._err(503, "ask", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "ask", "unknown", str(e))

        if p == "/api/run-tests":
            try:
                sys.path.insert(0, str(ROOT / "tests"))
                from run_tests import run_all
                summary, cases, full = run_all()
                out = ROOT / "tests" / "results" / "result_latest.json"
                with open(out, "w", encoding="utf-8") as f:
                    json.dump(full, f, ensure_ascii=False, indent=2)
                return self._send(200, {"ok": True, "summary": summary, "cases": cases})
            except Exception as e:
                return self._err(500, "run-tests", "unknown", str(e))

        if p == "/api/cards/confirm":
            """用户从 top5 候选中选一张：补画像/问题关联后入库，并生成答案。"""
            try:
                card = body.get("card") or {}
                pending_id = body.get("pending_id")
                question = body.get("question", "")
                pid = body.get("profile_id")
                profile = storage.get_profile(pid) if pid else body.get("profile")
                if not profile:
                    # 从 pending 会话找回上下文（内联画像场景未入画像库，直接用 pending 里的完整画像）
                    pend = storage.get_session(pending_id) if pending_id else None
                    if pend:
                        question = pend.get("question", question)
                        profile = pend.get("profile") or storage.get_profile(pend.get("profile_id"))
                if not profile and not card.get("linked_profile", {}).get("profile_id"):
                    return self._err(400, "cards", "invalid", "缺少画像上下文（profile_id/profile）")

                enriched = prof.enrich(profile or {})
                detected, _ = engine.parse(question, enriched)
                lang_decision = prof.effective_answer_language(enriched, question, detected)
                runtime_enriched = {**enriched, "answer_language": lang_decision["language"]}
                saved, created = card_store.add_card(
                    card, profile=profile, question=question,
                    source="user_selected", confirmed=True, confidence=card.get("confidence"),
                )
                saved["stage"] = "cold"
                saved["match_reason"] = "用户从候选中选用（置信度未达自动采纳阈值）"
                intent = engine.concretize(question, enriched, card=saved, card_source="user_selected")
                backend = backends.get_backend()
                _apply_delivery_language(intent, question, enriched, lang_decision)
                answer = backend.generate(intent, question=question, enriched=runtime_enriched)
                sid = storage.save_session({
                    "question": question, "profile_id": (profile or {}).get("profile_id"),
                    "intent": intent, "answer": answer, "backend": backend.name,
                    "route": "user_selected", "card_id": saved.get("card_id"),
                    "domain": lang_decision.get("domain"),
                    "answer_language": lang_decision["language"],
                    "language_decision": lang_decision,
                })
                # 确认后清除 pending 标记
                if pending_id:
                    pend = storage.get_session(pending_id)
                    if pend:
                        pend["kind"] = "resolved"
                        storage.save_session(pend)
                pend = storage.get_session(pending_id) if pending_id else None
                assessment = (pend or {}).get("assessment", "")
                return self._send(200, {"ok": True, "intent": intent, "answer": answer,
                                        "session_id": sid, "backend": backend.name,
                                        "route": "user_selected", "card_id": saved.get("card_id"),
                                        "created": created, "cards_count": card_store.stats()["count"],
                                        "assessment": assessment,
                                        "answer_language": lang_decision["language"],
                                        "language_decision": lang_decision})
            except RuntimeError as e:
                return self._err(503, "cards", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "cards", "unknown", str(e))

        if p == "/api/card/update":
            """统一编辑：按 source 修改入库卡或暂存卡的可编辑字段。"""
            cid = (body.get("card_id") or "").strip()
            source = body.get("source") or "library"
            fields = body.get("fields")
            if not cid:
                return self._err(400, "card", "invalid", "缺少 card_id")
            if not isinstance(fields, dict):
                return self._err(400, "card", "invalid", "fields 必须是对象")
            try:
                if source == "staging":
                    updated = card_lab.update_staged_card(cid, fields)
                else:
                    updated = card_store.update_card(cid, fields)
                if not updated:
                    return self._err(404, "card", "not_found", f"卡片 {cid} 不存在或不可编辑")
                return self._send(200, {"ok": True, "source": source, "card": updated})
            except Exception as e:
                return self._err(500, "card", "unknown", str(e))

        if p == "/api/card/delete":
            """统一删除：按 source 删除入库卡或暂存卡（不可恢复，前端二次确认）。"""
            cid = (body.get("card_id") or "").strip()
            source = body.get("source") or "library"
            if not cid:
                return self._err(400, "card", "invalid", "缺少 card_id")
            try:
                if source == "staging":
                    removed = card_lab.delete_staged_card(cid)
                    payload = {"ok": True, "deleted": cid,
                               "overview": card_lab.staging_overview()}
                else:
                    removed = card_store.delete_card(cid)
                    payload = {"ok": True, "deleted": cid, "stats": card_store.stats()}
                if not removed:
                    return self._err(404, "card", "not_found", f"卡片 {cid} 不存在（source={source}）")
                payload["word"] = removed.get("word_zh") or removed.get("word")
                return self._send(200, payload)
            except Exception as e:
                return self._err(500, "card", "unknown", str(e))

        if p == "/api/cards/delete":
            """删除单张卡片（不可恢复，前端二次确认）。"""
            cid = body.get("card_id")
            if not isinstance(cid, str) or not cid.strip():
                return self._err(400, "cards", "invalid", "缺少 card_id")
            try:
                removed = card_store.delete_card(cid.strip())
                if not removed:
                    return self._err(404, "cards", "not_found", f"卡片 {cid} 不存在")
                return self._send(200, {"ok": True, "deleted": cid.strip(),
                                        "word": removed.get("word_zh") or removed.get("word"),
                                        "stats": card_store.stats()})
            except Exception as e:
                return self._err(500, "cards", "unknown", str(e))

        if p == "/api/cards/reset":
            """清空动态卡片库，回到冷启动（演示用）。"""
            try:
                card_store._write({"meta": {"reset_at": __import__("datetime").datetime.now().isoformat(timespec="seconds")}, "cards": []})
                return self._send(200, {"ok": True, "stats": card_store.stats()})
            except Exception as e:
                return self._err(500, "cards", "unknown", str(e))

        # ---- 卡片实验台 (card lab) ----
        if p == "/api/labels/generate":
            try:
                labels = card_lab.generate_labels()
                return self._send(200, {"ok": True, **labels})
            except RuntimeError as e:
                return self._err(503, "lab", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "lab", "unknown", str(e))

        if p == "/api/lab/generate":
            try:
                limit = body.get("limit")
                limit = int(limit) if limit else None
                res = card_lab.generate_batch(limit=limit)
                return self._send(200, res)
            except RuntimeError as e:
                return self._err(503, "lab", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "lab", "unknown", str(e))

        if p == "/api/lab/review":
            try:
                card_ids = body.get("card_ids")
                res = card_lab.review_batch(card_ids=card_ids)
                return self._send(200, res)
            except RuntimeError as e:
                return self._err(503, "lab", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "lab", "unknown", str(e))

        if p == "/api/lab/confirm":
            try:
                card_ids = body.get("card_ids") or []
                if not card_ids:
                    return self._err(400, "lab", "invalid", "缺少 card_ids（人工确认需明确指定要入库的卡片）")
                res = card_lab.confirm_cards(card_ids)
                return self._send(200, res)
            except RuntimeError as e:
                return self._err(503, "lab", "unreachable", str(e))
            except Exception as e:
                return self._err(500, "lab", "unknown", str(e))

        if p == "/api/lab/reset":
            try:
                return self._send(200, {"ok": True, "overview": card_lab.reset_staging()})
            except Exception as e:
                return self._err(500, "lab", "unknown", str(e))

        # ---- 具象化意图历史 ----
        if p == "/api/sessions/delete":
            try:
                sid = (body.get("session_id") or "").strip()
                if not sid:
                    return self._err(400, "sessions", "invalid", "缺少 session_id")
                deleted = storage.delete_session(sid)
                if not deleted:
                    return self._err(404, "sessions", "not_found", f"会话 {sid} 不存在")
                return self._send(200, {"ok": True, "deleted": sid})
            except ValueError as e:
                return self._err(400, "sessions", "invalid", str(e))
            except Exception as e:
                return self._err(500, "sessions", "unknown", str(e))

        if p == "/api/sessions/clear":
            try:
                n = storage.clear_sessions()
                return self._send(200, {"ok": True, "cleared": n})
            except Exception as e:
                return self._err(500, "sessions", "unknown", str(e))

        if p == "/api/feedback":
            try:
                fb = body.get("feedback", body)
                image_name = None
                img = fb.get("image")
                if img:
                    b64 = img.split(",", 1)[1] if "," in img else img
                    image_name = storage.save_upload(base64.b64decode(b64))
                fb = {**fb, "image": image_name}
                fid = storage.save_feedback(fb)
                return self._send(200, {"ok": True, "feedback_id": fid})
            except Exception as e:
                return self._err(500, "feedback", "unknown", str(e))

        return self._err(404, "router", "not_found", f"未知路径 {p}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8849)
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[intent-engine] 服务已启动: http://{args.host}:{args.port}", flush=True)
    print(f"[intent-engine] 后端: {backends.load_config().get('backend')}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[intent-engine] 已停止", flush=True)
        srv.shutdown()


if __name__ == "__main__":
    main()
