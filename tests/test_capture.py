"""Phase 3 — capture flow + live WebSocket tests."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from app.ai import MockAI
from app.blobs import LocalBlobStore
from app.config import Settings
from app.live import live_ws_handler
from app.models import Case, CaseCreate, Geo, Visit, VisitCreate, now
from app.pipeline import Services
from app.security import new_challenge_code, new_id, new_token
from app.skills import load_lender_skill
from app.store import SQLiteRepo
from app.main import STAGE_NAMES, MAX_VIDEO_BYTES
from app.tasks import dispatch_analysis


def _test_settings(tmp_path: Path) -> Settings:
    return Settings(
        backend="local",
        use_vertex=False,
        gemini_api_key="",
        data_dir=tmp_path / "data",
        signing_secret="test-secret-32chars-long-enough",
        task_mode="inline",
        public_base_url="http://testserver",
        lender_keys={"test-lender-key": "lender-default"},
    )


def _build_app(settings: Settings) -> FastAPI:
    """Build a minimal test app using the same route logic as main.py."""

    @asynccontextmanager
    async def _lifespan(a: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        repo = SQLiteRepo(settings.data_dir / "test.db")
        blobs = LocalBlobStore(settings)
        ai = MockAI()
        skill = load_lender_skill(Path("skills") / "lender-default")
        svcs = Services(settings=settings, repo=repo, blobs=blobs, ai=ai)
        a.state.settings = settings
        a.state.repo = repo
        a.state.blobs = blobs
        a.state.ai = ai
        a.state.skill = skill
        a.state.services = svcs
        yield

    a = FastAPI(lifespan=_lifespan)

    # --- auth helper, reads from request.app.state ---
    def _lender(request: Request) -> str:
        key = request.headers.get("x-lender-key", "")
        lids: dict = getattr(request.app.state.settings, "lender_keys", {})
        lid = lids.get(key)
        if not lid:
            raise HTTPException(401, "Invalid X-Lender-Key")
        return lid

    @a.get("/health")
    async def health():
        return {"status": "ok", "backend": settings.backend, "mode": "local"}

    @a.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @a.get("/c/{token}")
    async def capture_page(token: str):
        html = Path("web") / "capture.html"
        if not html.is_file():
            raise HTTPException(404, "capture.html not found")
        return FileResponse(str(html), headers={"Cache-Control": "no-cache, no-store"})

    @a.get("/api/capture/{token}")
    async def capture_info(request: Request, token: str):
        repo = request.app.state.repo
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        case = repo.get_case(visit.case_id)
        if not case:
            raise HTTPException(404)
        lang = case.language or "hi"
        stage_name = STAGE_NAMES.get(lang, STAGE_NAMES["en"]).get(visit.required_stage, visit.required_stage)
        return {
            "first_name": (case.borrower_name or "").split()[0],
            "language": lang,
            "status": visit.status,
            "required_stage": visit.required_stage,
            "stage_name": stage_name,
            "ai": False,
            "borrower_message": visit.borrower_message,
            "live_ws_origin": "ws://testserver",
        }

    @a.post("/api/capture/{token}/start")
    async def capture_start(request: Request, token: str):
        repo = request.app.state.repo
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        if visit.status not in ("link_sent", "capturing"):
            raise HTTPException(409, f"Visit is {visit.status}")
        visit.status = "capturing"
        visit.started_at = now()
        repo.save_visit(visit)
        return {"challenge_code": visit.challenge_code}

    @a.post("/api/capture/{token}/upload-target")
    async def upload_target(request: Request, token: str):
        repo = request.app.state.repo
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        if visit.status != "capturing":
            raise HTTPException(409)
        base = str(request.base_url).rstrip("/")
        return {"method": "PUT", "url": f"{base}/api/capture/{token}/video"}

    @a.put("/api/capture/{token}/video")
    async def video_upload(request: Request, token: str):
        repo = request.app.state.repo
        blobs = request.app.state.blobs
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        if visit.status != "capturing":
            raise HTTPException(409)
        body = await request.body()
        if len(body) > MAX_VIDEO_BYTES:
            raise HTTPException(413, "Video too large")
        if not body:
            raise HTTPException(400, "Empty body")
        ct = request.headers.get("content-type", "video/mp4")
        ext = ".mp4" if "mp4" in ct else ".webm"
        key = f"video_{visit.id}{ext}"
        blobs.save(key, body, mime_type=ct)
        visit.video_key = key
        visit.video_mime = ct
        repo.save_visit(visit)
        return {"key": key}

    @a.post("/api/capture/{token}/complete")
    async def capture_complete(request: Request, token: str):
        repo = request.app.state.repo
        svcs = request.app.state.services
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        if visit.status not in ("capturing", "uploaded"):
            raise HTTPException(409)
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        if body.get("lat") and body.get("lng"):
            visit.geo = Geo(lat=float(body["lat"]), lng=float(body["lng"]))
        if not visit.video_key:
            raise HTTPException(400, "No video uploaded")
        visit.status = "uploaded"
        visit.uploaded_at = now()
        repo.save_visit(visit)
        await dispatch_analysis(svcs, visit.id, visit.case_id)
        return {"status": "analyzing"}

    @a.get("/api/capture/{token}/status")
    async def capture_status(request: Request, token: str):
        repo = request.app.state.repo
        visit = repo.get_visit_by_token(token)
        if not visit:
            raise HTTPException(404)
        return {
            "status": visit.status,
            "borrower_message": visit.borrower_message,
            "outcome": visit.decision.outcome if visit.decision else None,
        }

    @a.websocket("/api/capture/{token}/live")
    async def capture_live(websocket: WebSocket, token: str):
        repo = websocket.app.state.repo
        s = websocket.app.state.settings
        visit = repo.get_visit_by_token(token)
        if not visit or visit.status != "capturing":
            await websocket.close(code=4004)
            return
        case = repo.get_case(visit.case_id)
        borrower_name = case.borrower_name if case else "borrower"
        language = (case.language if case else None) or "hi"
        await live_ws_handler(websocket, visit, borrower_name, language, s)

    @a.post("/api/cases")
    async def create_case(request: Request):
        lender_id = _lender(request)
        body = await request.json()
        repo = request.app.state.repo
        cc = CaseCreate(**body)
        case = Case(id=new_id("case"), lender_id=lender_id, **cc.model_dump())
        repo.save_case(case)
        return case.model_dump(mode="json")

    @a.post("/api/cases/{case_id}/visits")
    async def create_visit(request: Request, case_id: str):
        lender_id = _lender(request)
        body = await request.json()
        repo = request.app.state.repo
        case = repo.get_case(case_id)
        if not case:
            raise HTTPException(404)
        if case.lender_id != lender_id:
            raise HTTPException(403)
        vc = VisitCreate(**body)
        token = new_token()
        visit = Visit(
            id=new_id("visit"),
            case_id=case.id,
            lender_id=lender_id,
            token=token,
            token_expires_at=now(),
            challenge_code=new_challenge_code(),
            required_stage=vc.required_stage,
        )
        repo.save_visit(visit)
        base = str(request.base_url).rstrip("/")
        result = visit.model_dump(mode="json")
        result["capture_url"] = f"{base}/c/{token}"
        result["share_text"] = f"लिंक: {base}/c/{token}"
        return result

    web_dir = Path("web")
    if web_dir.exists():
        a.mount("/static", StaticFiles(directory=str(web_dir), html=True), name="static")

    return a


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_full_capture_flow(tmp_path):
    """Create case → visit → start → upload video → complete → poll status."""
    settings = _test_settings(tmp_path)
    app = _build_app(settings)

    # Build a tiny real MP4
    video_path = tmp_path / "clip.mp4"
    out = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
    for _ in range(15):
        out.write(np.full((120, 160, 3), 100, dtype=np.uint8))
    out.release()
    video_bytes = video_path.read_bytes()

    with TestClient(app) as client:
        # 1 — create case
        r = client.post(
            "/api/cases",
            json={"borrower_name": "Priya Sharma", "loan_ref": "HL-TEST-C3-01", "language": "hi"},
            headers={"X-Lender-Key": "test-lender-key"},
        )
        assert r.status_code == 200, r.text
        case_id = r.json()["id"]

        # 2 — create visit → capture_url + share_text
        r = client.post(
            f"/api/cases/{case_id}/visits",
            json={"required_stage": "S3"},
            headers={"X-Lender-Key": "test-lender-key"},
        )
        assert r.status_code == 200, r.text
        visit_data = r.json()
        token = visit_data["token"]
        assert "/c/" in visit_data["capture_url"]
        assert visit_data["share_text"]

        # 3 — GET /api/capture/{token}
        r = client.get(f"/api/capture/{token}")
        assert r.status_code == 200
        info = r.json()
        assert info["first_name"] == "Priya"
        assert info["language"] == "hi"
        assert info["status"] == "link_sent"
        assert info["stage_name"]  # Hindi stage name e.g. दीवारें

        # 4 — POST /start
        r = client.post(f"/api/capture/{token}/start")
        assert r.status_code == 200
        code = r.json()["challenge_code"]
        assert len(code) == 3 and code.isdigit()

        # 5 — POST /upload-target
        r = client.post(f"/api/capture/{token}/upload-target")
        assert r.status_code == 200
        up = r.json()
        assert up["method"] == "PUT"
        assert "/video" in up["url"]

        # 6 — PUT /video
        r = client.put(
            f"/api/capture/{token}/video",
            content=video_bytes,
            headers={"Content-Type": "video/mp4"},
        )
        assert r.status_code == 200, r.text
        assert "key" in r.json()

        # 7 — POST /complete (triggers inline MockAI analysis)
        r = client.post(
            f"/api/capture/{token}/complete",
            json={"lat": 19.076, "lng": 72.877},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "analyzing"

        # 8 — GET /status
        r = client.get(f"/api/capture/{token}/status")
        assert r.status_code == 200
        st = r.json()
        assert st["status"] in ("analyzing", "decided", "reviewed", "uploaded")


def test_capture_page_served(tmp_path):
    settings = _test_settings(tmp_path)
    app = _build_app(settings)
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok", "backend": "local", "mode": "local"}

        r = client.get("/healthz")
        assert r.status_code == 200

        if (Path("web") / "capture.html").exists():
            r = client.get("/c/sometoken")
            # 200 regardless of token (page served, JS handles redirect)
            assert r.status_code == 200
            assert "no-cache" in r.headers.get("cache-control", "")


def test_lender_auth_required(tmp_path):
    settings = _test_settings(tmp_path)
    app = _build_app(settings)
    with TestClient(app) as client:
        r = client.post("/api/cases", json={"borrower_name": "X", "loan_ref": "Y"})
        assert r.status_code == 401


def test_live_ws_mock_guide(tmp_path):
    """WebSocket /live with mock guide (no API key) should deliver caption + done."""
    settings = _test_settings(tmp_path)
    app = _build_app(settings)

    with TestClient(app) as client:
        r = client.post(
            "/api/cases",
            json={"borrower_name": "Suresh Kumar", "loan_ref": "HL-LIVE-01", "language": "hi"},
            headers={"X-Lender-Key": "test-lender-key"},
        )
        assert r.status_code == 200, r.text
        case_id = r.json()["id"]

        r = client.post(
            f"/api/cases/{case_id}/visits",
            json={"required_stage": "S3"},
            headers={"X-Lender-Key": "test-lender-key"},
        )
        assert r.status_code == 200, r.text
        token = r.json()["token"]

        # Start capturing so WS endpoint accepts
        r = client.post(f"/api/capture/{token}/start")
        assert r.status_code == 200

        received_types: list[str] = []
        messages: list[dict] = []
        with client.websocket_connect(f"/api/capture/{token}/live") as ws:
            for _ in range(30):
                try:
                    data = ws.receive()
                except Exception:
                    break
                if "bytes" in data:
                    received_types.append("audio")
                elif "text" in data:
                    msg = json.loads(data["text"])
                    received_types.append(msg["type"])
                    messages.append(msg)
                    if msg["type"] == "done":
                        break

        assert len(received_types) > 0
        # The phone page only shows captions marked as the guide's and ticks views by the "view" field
        assert any(m["type"] == "caption" and m.get("who") == "guide" and m.get("text") for m in messages)
        assert all("view" in m for m in messages if m["type"] == "view")
        assert "done" in received_types
