"""Nirmaan FastAPI application — borrower capture routes and lender dashboard routes."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from statistics import median
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles

from app.ai import AI, MockAI, make_ai
from app.blobs import LocalBlobStore, make_blob_store
from app.config import Settings, get_settings
from app.copilot import build_tools, copilot_system
from app.integrations import DecisionSink, verify_payload
from app.insights import analytics as compute_analytics, effective_outcome, ledger, risk
from app.live import live_ws_handler
from app.models import AuditEvent, Case, CaseCreate, Geo, Review, Visit, VisitCreate, now
from app.pipeline import Services, apply_review
from app.prompts import plan_prompt
from app.report import render_report
from app.security import new_challenge_code, new_id, new_token, require_lender, sign_url, verify_signed_url
from app.skills import LenderSkill, load_lender_skill
from app.store import FirestoreRepo, Repo, SQLiteRepo
from app.tasks import dispatch_analysis, process_pubsub_message
import hmac
import json

logger = logging.getLogger("nirmaan.main")

STAGE_NAMES: dict[str, dict[str, str]] = {
    "hi": {
        "S0": "केवल प्लॉट",
        "S1": "नींव",
        "S2": "प्लिंथ पूरा",
        "S3": "लिंटल तक दीवारें",
        "S4": "छत की ढलाई",
        "S5": "प्लास्टर और फिटिंग",
        "S6": "घर तैयार",
    },
    "en": {
        "S0": "Plot only",
        "S1": "Foundation",
        "S2": "Plinth complete",
        "S3": "Walls to lintel",
        "S4": "Roof slab cast",
        "S5": "Plastered and services in",
        "S6": "Finished",
    },
    "bn": {
        "S0": "শুধু জমি",
        "S1": "ভিত",
        "S2": "প্লিন্থ সম্পূর্ণ",
        "S3": "লিন্টেল পর্যন্ত দেওয়াল",
        "S4": "ছাদ ঢালাই",
        "S5": "প্লাস্টার ও ফিটিং",
        "S6": "বাড়ি সম্পূর্ণ",
    },
}

MAX_VIDEO_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_PLAN_BYTES = 20 * 1024 * 1024
PLAN_MIME = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class CopilotIn(BaseModel):
    question: str
    history: list[dict] = []


def _get_services(request: Request) -> Services:
    return request.app.state.services


def _get_repo(request: Request) -> Repo:
    return request.app.state.repo


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_blobs(request: Request):
    return request.app.state.blobs


def _get_skill(request: Request) -> LenderSkill:
    return request.app.state.skill


def _resolve_visit(token: str, repo: Repo) -> Visit:
    visit = repo.get_visit_by_token(token)
    if not visit:
        raise HTTPException(404, "Visit not found")
    return visit


def _resolve_case(visit: Visit, repo: Repo) -> Case:
    case = repo.get_case(visit.case_id)
    if not case:
        raise HTTPException(404, "Case not found")
    return case


def _serialize_visit(visit: Visit, request: Request) -> dict[str, Any]:
    """Serializes a Visit for lender responses with signed URLs and without the secret token."""
    blobs = _get_blobs(request)
    settings = _get_settings(request)
    if settings.backend == "gcp" and settings.public_base_url:
        base = settings.public_base_url.rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")

    d = visit.model_dump(mode="json")
    d.pop("token", None)
    d["capture_url"] = f"{base}/c/{visit.token}"
    d["video_url"] = blobs.signed_url(visit.video_key) if visit.video_key else None

    for ev in d.get("evidence", []):
        fk = ev.get("frame_key")
        ak = ev.get("annotated_key")
        ev["url"] = blobs.signed_url(fk) if fk else None
        ev["annotated_url"] = blobs.signed_url(ak) if ak else None

    if isinstance(d.get("timings"), dict):
        if "total" in d["timings"] and "total_s" not in d["timings"]:
            d["timings"]["total_s"] = d["timings"]["total"]

    if isinstance(d.get("usage"), dict) and "models" not in d["usage"]:
        models_map: dict[str, int] = {}
        in_tok = 0
        out_tok = 0
        for u in list(d["usage"].values()):
            if isinstance(u, dict) and u.get("model"):
                m = str(u["model"])
                t = int(
                    u.get("total_tokens")
                    or (u.get("input_tokens", 0) + u.get("output_tokens", 0))
                    or u.get("tokens", 0)
                )
                models_map[m] = models_map.get(m, 0) + t
                in_tok += int(u.get("input_tokens", 0) or 0)
                out_tok += int(u.get("output_tokens", 0) or 0)
        d["usage"]["models"] = models_map
        d["usage"]["input_tokens"] = in_tok
        d["usage"]["output_tokens"] = out_tok

    return d


_REVIEWED_MSG = {
    "release": {
        "hi": "अच्छी ख़बर! हमारे इंजीनियर ने आपका वीडियो देखकर यह चरण पक्का कर दिया है। अगली किस्त जारी कर दी गई है। धन्यवाद।",
        "bn": "সুখবর! আমাদের ইঞ্জিনিয়ার আপনার ভিডিও দেখে এই ধাপটি নিশ্চিত করেছেন। পরের কিস্তি ছাড়া হয়েছে। ধন্যবাদ।",
        "en": "Good news! Our engineer has checked your video and confirmed this stage. Your next instalment has been released. Thank you.",
    },
    "hold": {
        "hi": "हमारे इंजीनियर ने आपका वीडियो देख लिया है। आपका बैंक जल्द ही अगले कदम के बारे में आपसे बात करेगा। धन्यवाद।",
        "bn": "আমাদের ইঞ্জিনিয়ার আপনার ভিডিও দেখেছেন। পরের ধাপ নিয়ে আপনার ব্যাঙ্ক শিগগিরই আপনার সঙ্গে কথা বলবে। ধন্যবাদ।",
        "en": "Our engineer has looked at your video. Your lender will contact you soon about the next step. Thank you.",
    },
}


def _borrower_message(visit: Any, lang: str) -> str | None:
    """After an engineer review, the borrower sees the engineer's outcome instead of the earlier waiting note."""
    review = getattr(visit, "review", None)
    if review and review.outcome in _REVIEWED_MSG:
        msgs = _REVIEWED_MSG[review.outcome]
        return msgs.get(lang, msgs["hi"])
    return visit.borrower_message


def create_app(
    custom_settings: Settings | None = None,
    custom_ai: AI | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = custom_settings or get_settings()
        app.state.settings = settings

        if settings.backend == "gcp":
            repo: Repo = FirestoreRepo(project=settings.gcp_project)
        else:
            db_file = Path(settings.data_dir) / "nirmaan.db"
            db_file.parent.mkdir(parents=True, exist_ok=True)
            repo = SQLiteRepo(db_path=db_file)
        app.state.repo = repo

        blobs = make_blob_store(settings)
        app.state.blobs = blobs

        ai = custom_ai or make_ai(settings)
        app.state.ai = ai

        skill_path = Path(settings.skills_dir) / "lender-default"
        if not skill_path.exists():
            skill_path = Path("skills") / "lender-default"
        skill = load_lender_skill(skill_path)
        app.state.skill = skill

        app.state.services = Services(settings=settings, repo=repo, blobs=blobs, ai=ai, sink=DecisionSink(settings))
        probe_task = None
        if hasattr(ai, "run_argon_probe_loop") and settings.use_vertex:
            import asyncio
            probe_task = asyncio.create_task(ai.run_argon_probe_loop(600.0))
        yield
        if probe_task is not None:
            probe_task.cancel()
        if hasattr(repo, "close"):
            repo.close()

    application = FastAPI(
        title="Nirmaan AI Site Verification",
        description="AI site verification for Indian home loans",
        version="0.3.0",
        lifespan=lifespan,
        # No public API explorer in production. Local and test runs keep /docs.
        docs_url=None if getattr(custom_settings or get_settings(), "backend", "") == "gcp" else "/docs",
        redoc_url=None if getattr(custom_settings or get_settings(), "backend", "") == "gcp" else "/redoc",
        openapi_url=None if getattr(custom_settings or get_settings(), "backend", "") == "gcp" else "/openapi.json",
    )

    @application.middleware("http")
    async def static_no_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "no-cache"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(self)")
        return response

    # ── Health ────────────────────────────────────────────────────────────────

    @application.get("/health")
    async def health(request: Request) -> dict[str, Any]:
        settings: Settings = getattr(request.app.state, "settings", custom_settings or get_settings())
        return {
            "status": "ok",
            "backend": settings.backend,
            "mode": "vertex" if settings.use_vertex else "local",
        }

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # ── Pages & Static ────────────────────────────────────────────────────────

    @application.get("/c/{token}")
    async def capture_page(token: str) -> FileResponse:
        html = Path("web") / "capture.html"
        if not html.is_file():
            raise HTTPException(404, "capture.html not found")
        return FileResponse(
            str(html),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    @application.get("/dashboard")
    async def dashboard_page() -> FileResponse:
        html = Path("web") / "dashboard.html"
        if not html.is_file():
            raise HTTPException(404, "dashboard.html not found")
        return FileResponse(
            str(html),
            headers={"Cache-Control": "no-cache"},
        )

    # ── Blob serving ──────────────────────────────────────────────────────────

    @application.get("/api/blobs/{key:path}")
    async def serve_blob(key: str, exp: int, sig: str, request: Request) -> Response:
        blobs = _get_blobs(request)
        if not hasattr(blobs, "verify_signature"):
            raise HTTPException(404, "Blob not found")
        if not blobs.verify_signature(key, int(exp), sig):
            raise HTTPException(403, "Invalid or expired blob link")
        result = blobs.get(key)
        if not result:
            raise HTTPException(404, "Blob not found")
        data, mime = result
        return Response(content=data, media_type=mime)

    # ── Borrower capture routes ───────────────────────────────────────────────

    @application.get("/api/capture/{token}")
    async def capture_info(token: str, request: Request) -> dict[str, Any]:
        repo = _get_repo(request)
        settings = _get_settings(request)
        skill = _get_skill(request)
        visit = _resolve_visit(token, repo)
        case = _resolve_case(visit, repo)

        lang = case.language or "hi"
        stage_name = skill.label(visit.required_stage, lang)
        first_name = (case.borrower_name or "").split()[0]

        base = str(request.base_url).rstrip("/")
        ws_origin = base.replace("http://", "ws://").replace("https://", "wss://")
        if settings.live_ws_origin:
            ws_origin = settings.live_ws_origin

        return {
            "first_name": first_name,
            "language": lang,
            "status": visit.status,
            "required_stage": visit.required_stage,
            "stage_name": stage_name,
            "ai": bool(settings.gemini_api_key and settings.gemini_api_key.strip()),
            "borrower_message": _borrower_message(visit, lang),
            "live_ws_origin": ws_origin,
        }

    @application.post("/api/capture/{token}/start")
    async def capture_start(token: str, request: Request) -> dict[str, str]:
        repo = _get_repo(request)
        visit = _resolve_visit(token, repo)
        if visit.status not in ("link_sent", "capturing"):
            raise HTTPException(409, f"Visit is {visit.status}")
        visit.status = "capturing"
        visit.started_at = now()
        repo.save_visit(visit)
        repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=visit.case_id,
                visit_id=visit.id,
                actor="borrower",
                type="capture_started",
                detail={"required_stage": visit.required_stage},
            )
        )
        return {"challenge_code": visit.challenge_code}

    @application.post("/api/capture/{token}/upload-target")
    async def capture_upload_target(token: str, request: Request) -> dict[str, Any]:
        repo = _get_repo(request)
        settings = _get_settings(request)
        visit = _resolve_visit(token, repo)
        if visit.status != "capturing":
            raise HTTPException(409, f"Visit is {visit.status}, expected capturing")

        body: dict = {}
        try:
            body = await request.json()
        except Exception:
            pass
        mime = (body.get("mime") or "video/webm").strip()
        file_name = (body.get("file_name") or "").strip()

        if settings.backend == "gcp":
            ext = ".mp4" if ("mp4" in mime.lower() or file_name.lower().endswith(".mp4")) else ".webm"
            key = f"visits/{visit.id}/walkaround{ext}"
            blobs = _get_blobs(request)
            put_url = blobs.signed_upload_url(key, mime_type=mime, expires_in_s=900)
            visit.video_key = key
            visit.video_mime = mime
            if file_name:
                visit.source_name = file_name
            repo.save_visit(visit)
            return {
                "method": "PUT",
                "url": put_url,
                "headers": {"Content-Type": mime},
                "key": key,
            }

        base = str(request.base_url).rstrip("/")
        put_url = f"{base}/api/capture/{token}/video"
        if file_name:
            visit.source_name = file_name
            repo.save_visit(visit)
        return {"method": "PUT", "url": put_url, "headers": {"Content-Type": mime}}

    @application.put("/api/capture/{token}/video")
    async def capture_video_upload(token: str, request: Request) -> dict[str, str]:
        repo = _get_repo(request)
        settings = _get_settings(request)
        if settings.backend == "gcp":
            raise HTTPException(400, "Direct upload not supported in cloud mode")

        visit = _resolve_visit(token, repo)
        if visit.status != "capturing":
            raise HTTPException(409, f"Visit is {visit.status}")

        body = await request.body()
        if len(body) > MAX_VIDEO_BYTES:
            raise HTTPException(413, f"Video too large (max {MAX_VIDEO_BYTES // 1024 // 1024} MB)")
        if not body:
            raise HTTPException(400, "Empty video body")

        ct = request.headers.get("content-type", "video/webm")
        ext = ".mp4" if "mp4" in ct else ".webm"
        key = f"video_{visit.id}{ext}"

        blobs = _get_blobs(request)
        blobs.save(key, body, mime_type=ct)

        visit.video_key = key
        visit.video_mime = ct
        repo.save_visit(visit)
        return {"key": key}

    @application.post("/api/capture/{token}/complete")
    async def capture_complete(token: str, request: Request) -> dict[str, str]:
        repo = _get_repo(request)
        services = _get_services(request)
        visit = _resolve_visit(token, repo)
        if visit.status not in ("capturing", "uploaded"):
            raise HTTPException(409, f"Visit is {visit.status}")

        body: dict = {}
        try:
            body = await request.json()
        except Exception:
            pass

        geo_obj = body.get("geo") if isinstance(body.get("geo"), dict) else body
        if isinstance(geo_obj, dict) and geo_obj.get("lat") is not None and geo_obj.get("lng") is not None:
            visit.geo = Geo(
                lat=float(geo_obj["lat"]),
                lng=float(geo_obj["lng"]),
                accuracy_m=float(geo_obj.get("accuracy_m", 0)) or None,
            )

        if body.get("source_name"):
            visit.source_name = str(body["source_name"])

        if not visit.video_key:
            raise HTTPException(400, "No video uploaded yet")

        visit.status = "uploaded"
        visit.uploaded_at = now()
        repo.save_visit(visit)
        repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=visit.case_id,
                visit_id=visit.id,
                actor="borrower",
                type="video_uploaded",
                detail={"video_key": visit.video_key, "geo_shared": bool(visit.geo)},
            )
        )

        await dispatch_analysis(services, visit.id, visit.case_id)
        return {"status": "analyzing"}

    @application.get("/api/capture/{token}/status")
    async def capture_status(token: str, request: Request) -> dict[str, Any]:
        repo = _get_repo(request)
        visit = _resolve_visit(token, repo)
        case = repo.get_case(visit.case_id)
        return {
            "status": visit.status,
            "borrower_message": _borrower_message(visit, (case.language if case else None) or "hi"),
            "outcome": effective_outcome(visit),
            "error": visit.error,
        }

    @application.websocket("/api/capture/{token}/live")
    async def capture_live(token: str, websocket: WebSocket) -> None:
        repo = websocket.app.state.repo
        settings = websocket.app.state.settings

        visit = repo.get_visit_by_token(token)
        if not visit or visit.status != "capturing":
            await websocket.close(code=4004, reason="Visit not in capturing status")
            return

        case = repo.get_case(visit.case_id)
        borrower_name = case.borrower_name if case else "borrower"
        language = (case.language if case else None) or "hi"

        await live_ws_handler(websocket, visit, borrower_name, language, settings)

    # ── Internal Pub/Sub push route ───────────────────────────────────────────

    @application.post("/internal/tasks/analyze")
    async def internal_task_analyze(
        request: Request,
        secret: str = "",
    ) -> dict[str, Any]:
        settings = _get_settings(request)
        expected = settings.task_secret or ""
        if not secret or not expected or not hmac.compare_digest(secret.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(403, "Invalid task secret")

        raw_body = await request.body()
        try:
            visit = await process_pubsub_message(_get_services(request), raw_body)
        except Exception as ex:
            # The pipeline has already marked the visit failed and written an audit event. Acknowledge the
            # message, otherwise Pub/Sub retries it for days and pays for the same failing analysis each time.
            logger.error("Analysis task failed and was acknowledged: %s", ex)
            return {"status": "failed", "error": str(ex)[:200]}
        return {
            "status": "ok",
            "visit_id": visit.id if visit else None,
            "outcome": effective_outcome(visit) if visit else None,
        }

    @application.post("/internal/lender-system/webhook", include_in_schema=False)
    async def demo_lender_system(request: Request) -> dict[str, str]:
        """Stands in for a lender's loan system in the demo: it verifies the signature like a real receiver would
        and records that the loan system accepted the decision."""
        body = await request.body()
        settings = _get_settings(request)
        if not verify_payload(settings.webhook_secret, body, request.headers.get("X-Nirmaan-Signature", "")):
            raise HTTPException(401, "Bad signature")
        data = json.loads(body)
        _get_repo(request).save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=data["case_id"],
                visit_id=data.get("visit_id"),
                actor="loan system",
                type="loan_system_updated",
                detail={"event": data.get("event"), "outcome": data.get("outcome")},
            )
        )
        return {"status": "accepted"}

    # ── Lender dashboard routes ───────────────────────────────────────────────

    @application.get("/api/me")
    async def get_me(
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, str]:
        ai_obj = getattr(request.app.state, "ai", None)
        settings = _get_settings(request)
        if isinstance(ai_obj, MockAI):
            ai_mode = "mock"
        elif settings.use_vertex:
            ai_mode = "vertex"
        else:
            ai_mode = "gemini"
        return {"lender_id": lender_id, "ai": ai_mode}

    @application.get("/api/skills/{skill_id}")
    async def get_skill(
        skill_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        settings = _get_settings(request)
        skill_dir = Path(settings.skills_dir) / skill_id
        if skill_dir.is_dir() and (skill_dir / "stages.yaml").is_file():
            sk = load_lender_skill(skill_dir, skill_id=skill_id)
        else:
            sk = _get_skill(request)
        return {
            "id": sk.skill_id,
            "name": sk.skill_id,
            "stages": [s.model_dump(mode="json") for s in sk.stages],
            "policy": sk.policy.model_dump(mode="json"),
        }

    @application.get("/api/stats")
    async def get_stats(
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        cases = repo.list_cases(lender_id)
        visits = repo.list_visits(lender_id)

        active_cases = sum(1 for c in cases if c.status == "active")
        awaiting_capture = sum(1 for v in visits if v.status in ("link_sent", "capturing"))
        needs_review = sum(
            1 for v in visits if v.status == "decided" and v.decision and v.decision.outcome == "review"
        )
        released = sum(1 for v in visits if effective_outcome(v) == "release")

        durations: list[float] = []
        for v in visits:
            if v.status in ("decided", "reviewed") and isinstance(v.timings, dict):
                t_s = v.timings.get("total_s") or v.timings.get("total")
                if isinstance(t_s, (int, float)) and t_s > 0:
                    durations.append(float(t_s))

        return {
            "cases": active_cases,
            "awaiting_capture": awaiting_capture,
            "needs_review": needs_review,
            "released": released,
            "median_decision_s": round(median(durations), 1) if durations else None,
        }

    @application.get("/api/cases")
    async def list_lender_cases(
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> list[dict[str, Any]]:
        repo = _get_repo(request)
        cases = repo.list_cases(lender_id)
        out: list[dict[str, Any]] = []
        for c in cases:
            c_dict = c.model_dump(mode="json")
            c_visits = repo.list_visits_for_case(c.id)
            if c_visits:
                lv = max(c_visits, key=lambda v: v.created_at)
                c_dict["latest_visit"] = {
                    "id": lv.id,
                    "status": lv.status,
                    "required_stage": lv.required_stage,
                    "outcome": effective_outcome(lv),
                    "created_at": lv.created_at.isoformat(),
                }
            else:
                c_dict["latest_visit"] = None
            out.append(c_dict)
        return out

    @application.post("/api/cases")
    async def create_case(
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        body = await request.json()
        repo = _get_repo(request)

        cc = CaseCreate(**body)
        case = Case(
            id=new_id("case"),
            lender_id=lender_id,
            **cc.model_dump(),
        )
        repo.save_case(case)
        repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=case.id,
                actor=lender_id,
                type="case_created",
                detail={"borrower_name": case.borrower_name, "loan_ref": case.loan_ref},
            )
        )
        return case.model_dump(mode="json")

    @application.get("/api/cases/{case_id}")
    async def get_case_detail(
        case_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        blobs = _get_blobs(request)
        skill = _get_skill(request)

        case = repo.get_case(case_id)
        if not case or case.lender_id != lender_id:
            raise HTTPException(404, "Case not found")

        visits = repo.list_visits_for_case(case_id)
        events = repo.list_events_for_case(case_id)

        lg = ledger(case, visits, skill)
        rk = risk(case, visits, skill)
        plan_url = blobs.signed_url(case.plan_key) if case.plan_key else None

        anchor_visit = repo.get_visit(case.anchor_visit_id) if case.anchor_visit_id else None
        anchor_serialized = _serialize_visit(anchor_visit, request) if anchor_visit else None

        return {
            "case": case.model_dump(mode="json"),
            "visits": [_serialize_visit(v, request) for v in visits],
            "events": [e.model_dump(mode="json") for e in events],
            "ledger": lg,
            "risk": rk,
            "plan_url": plan_url,
            "anchor": anchor_serialized,
        }

    @application.post("/api/cases/{case_id}/visits")
    async def create_visit(
        case_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        body = await request.json()
        repo = _get_repo(request)
        skill = _get_skill(request)

        case = repo.get_case(case_id)
        if not case or case.lender_id != lender_id:
            raise HTTPException(404, "Case not found")

        vc = VisitCreate(**body)
        token = new_token()
        visit = Visit(
            id=new_id("visit"),
            case_id=case.id,
            lender_id=lender_id,
            token=token,
            token_expires_at=now() + timedelta(hours=72),
            challenge_code=new_challenge_code(),
            required_stage=vc.required_stage,
            instalment=vc.instalment,
            note=vc.note,
        )
        repo.save_visit(visit)
        repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=case.id,
                visit_id=visit.id,
                actor=lender_id,
                type="link_created",
                detail={"required_stage": visit.required_stage, "instalment": visit.instalment},
            )
        )

        result = _serialize_visit(visit, request)
        capture_url = result["capture_url"]
        borrower_first = (case.borrower_name or "").split()[0]
        stage_name = skill.label(vc.required_stage, case.language or "hi")
        share = {
            "hi": f"नमस्ते {borrower_first}! चरण {vc.required_stage} ({stage_name}) की जांच के लिए इस लिंक पर जाएं: {capture_url}",
            "bn": f"নমস্কার {borrower_first}! ধাপ {vc.required_stage} ({stage_name}) যাচাইয়ের জন্য এই লিংকে যান: {capture_url}",
            "en": f"Hello {borrower_first}! Please open this link to show stage {vc.required_stage} ({stage_name}) of your house: {capture_url}",
        }
        result["share_text"] = share.get(case.language or "hi", share["hi"])
        return result

    @application.get("/api/visits/{visit_id}")
    async def get_visit_detail(
        visit_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        visit = repo.get_visit(visit_id)
        if not visit or visit.lender_id != lender_id:
            raise HTTPException(404, "Visit not found")
        return _serialize_visit(visit, request)

    @application.post("/api/visits/{visit_id}/review")
    async def review_visit(
        visit_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        services = _get_services(request)

        visit = repo.get_visit(visit_id)
        if not visit or visit.lender_id != lender_id:
            raise HTTPException(404, "Visit not found")

        body = await request.json()
        rev = Review(
            reviewer=(body.get("reviewer") or "Engineer").strip(),
            outcome=body["outcome"],
            note=(body.get("note") or "").strip(),
            set_anchor=bool(body.get("set_anchor", False)),
        )
        updated = apply_review(services, visit_id, rev, actor=rev.reviewer)
        case = repo.get_case(updated.case_id)
        if case:
            from app.pipeline import _publish

            await _publish(services, "visit.reviewed", case, updated)
        return _serialize_visit(updated, request)

    @application.post("/api/visits/{visit_id}/reanalyze")
    async def reanalyze_visit(
        visit_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        services = _get_services(request)

        visit = repo.get_visit(visit_id)
        if not visit or visit.lender_id != lender_id:
            raise HTTPException(404, "Visit not found")
        if not visit.video_key:
            raise HTTPException(400, "No video uploaded for this visit")
        if visit.status in ("uploaded", "analyzing"):
            raise HTTPException(409, "This visit is already being analysed")

        visit.status = "analyzing"
        visit.error = None
        repo.save_visit(visit)

        await dispatch_analysis(services, visit.id, visit.case_id)
        refreshed = repo.get_visit(visit_id) or visit
        return _serialize_visit(refreshed, request)

    @application.get("/api/risk")
    async def get_portfolio_risk(
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> list[dict[str, Any]]:
        repo = _get_repo(request)
        skill = _get_skill(request)
        cases = repo.list_cases(lender_id)
        rows = [risk(c, repo.list_visits_for_case(c.id), skill) for c in cases]
        rows.sort(key=lambda r: r["score"], reverse=True)
        return rows

    @application.get("/api/analytics")
    async def get_analytics(
        request: Request,
        days: int = 30,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        repo = _get_repo(request)
        skill = _get_skill(request)
        settings = _get_settings(request)
        cases = repo.list_cases(lender_id)
        visits = repo.list_visits(lender_id)
        lessons = repo.recent_lessons(lender_id, limit=1000)
        return compute_analytics(
            cases=cases,
            visits=visits,
            lessons=lessons,
            skill=skill,
            lessons_in_prompt=settings.lessons_in_prompt,
            days=max(7, min(days, 180)),
        )

    @application.post("/api/cases/{case_id}/plan")
    async def upload_plan(
        case_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, Any]:
        """Upload the approved building plan. Gemini reads it once and every later visit is checked against it."""
        repo = _get_repo(request)
        case = repo.get_case(case_id)
        if not case or case.lender_id != lender_id:
            raise HTTPException(404, "Case not found")
        mime = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if mime not in PLAN_MIME:
            raise HTTPException(415, "Upload the plan as a PDF, JPEG, PNG or WebP file")
        data = await request.body()
        if not data:
            raise HTTPException(400, "The plan file is empty")
        if len(data) > MAX_PLAN_BYTES:
            raise HTTPException(413, "The plan file is larger than 20 MB")
        try:
            facts, _usage = await request.app.state.ai.read_plan(data, mime, plan_prompt())
        except Exception as ex:
            logger.warning("Plan reading failed for %s: %s", case_id, ex)
            raise HTTPException(502, "Gemini could not read this plan right now. Try again in a minute.")
        key = f"cases/{case.id}/approved_plan.{PLAN_MIME[mime]}"
        _get_blobs(request).save(key, data, mime_type=mime)
        case.plan_key, case.plan_mime, case.plan_facts = key, mime, facts
        repo.save_case(case)
        repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=case.id,
                actor=lender_id,
                type="plan_uploaded",
                detail={"floors_approved": facts.floors_approved},
            )
        )
        return facts.model_dump(mode="json")

    @application.post("/api/copilot")
    async def copilot(
        body: CopilotIn,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, str]:
        question = body.question.strip()[:800]
        if not question:
            raise HTTPException(400, "Ask a question")
        history = [
            {"role": h["role"], "text": h["text"][:2000]}
            for h in body.history
            if h.get("role") in ("user", "model") and isinstance(h.get("text"), str)
        ]
        tools = build_tools(_get_repo(request), lender_id, _get_skill(request))
        fns = {f.__name__: f for f in tools}
        # A compact snapshot up front answers most questions in one model call instead of several tool round trips.
        snapshot = {
            "summary": fns["portfolio_summary"](),
            "risk_top": fns["portfolio_risk"]()[:15],
            "review_queue": fns["visits_needing_review"]()[:15],
        }
        system = copilot_system(lender_id) + "\n\nCurrent portfolio snapshot (JSON):\n" + json.dumps(snapshot, default=str)
        try:
            answer, _usage = await request.app.state.ai.copilot(system, history, question, tools)
        except Exception as ex:
            logger.warning("Copilot failed: %s", ex)
            raise HTTPException(502, "Ask Gemini is busy right now. Try again in a minute.")
        return {"answer": answer or "I could not find that in your loan data."}

    @application.post("/api/visits/{visit_id}/report-link")
    async def report_link(
        visit_id: str,
        request: Request,
        lender_id: str = Depends(require_lender),
    ) -> dict[str, str]:
        visit = _get_repo(request).get_visit(visit_id)
        if not visit or visit.lender_id != lender_id:
            raise HTTPException(404, "Visit not found")
        query = sign_url(f"report:{visit.id}", _get_settings(request).signing_secret, expires_in=900)
        return {"url": f"/report/{visit.id}?{query}"}

    @application.get("/report/{visit_id}", include_in_schema=False)
    async def report_page(visit_id: str, exp: int, sig: str, request: Request) -> HTMLResponse:
        if not verify_signed_url(f"report:{visit_id}", exp, sig, _get_settings(request).signing_secret):
            raise HTTPException(403, "This report link has expired. Open it again from the dashboard.")
        repo = _get_repo(request)
        visit = repo.get_visit(visit_id)
        case = repo.get_case(visit.case_id) if visit else None
        if not visit or not case:
            raise HTTPException(404, "Visit not found")
        html = render_report(
            case, _serialize_visit(visit, request), _get_skill(request), repo.list_events_for_case(case.id)
        )
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    web_dir = Path("web")
    if web_dir.exists():
        application.mount(
            "/static",
            StaticFiles(directory=str(web_dir), html=True),
            name="static",
        )

    return application


app = create_app()
