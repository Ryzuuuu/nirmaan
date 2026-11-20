"""Plan upload, Copilot, audit report, analytics chart data and safe Pub/Sub handling."""
from __future__ import annotations

import base64
import json

from fastapi.testclient import TestClient

from app.ai import MockAI
from app.config import Settings
from app.main import create_app
from tests.test_flow import _make_video, _submit_capture

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
H = {"X-Lender-Key": "demo-lender-key"}
OTHER = {"X-Lender-Key": "other-lender-key"}


def _app(tmp_path):
    settings = Settings(
        backend="local", use_vertex=False, gemini_api_key="", data_dir=tmp_path / "data",
        signing_secret="routes-test-secret-key-32-bytes", task_secret="task-secret", task_mode="inline",
        public_base_url="http://testserver", lender_keys="demo:demo-lender-key,other:other-lender-key",
    )
    return create_app(custom_settings=settings, custom_ai=MockAI())


def _case_with_visit(client, tmp_path):
    case = client.post("/api/cases", headers=H, json={
        "borrower_name": "Sunita Devi", "loan_ref": "HL-T-1", "address": "Kolkata", "language": "hi",
        "sanctioned_amount": 1000000.0}).json()
    visit = client.post(f"/api/cases/{case['id']}/visits", headers=H, json={"required_stage": "S3"}).json()
    _submit_capture(client, visit["capture_url"], _make_video(tmp_path / "v.mp4"))
    return case, visit


def test_plan_upload_reads_facts_and_rejects_bad_files(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        case, _ = _case_with_visit(client, tmp_path)
        url = f"/api/cases/{case['id']}/plan"
        assert client.post(url, headers={**H, "Content-Type": "text/plain"}, content=b"x").status_code == 415
        assert client.post(url, headers={**H, "Content-Type": "image/png"}, content=b"").status_code == 400
        assert client.post(url, headers={**OTHER, "Content-Type": "image/png"}, content=PNG).status_code == 404
        r = client.post(url, headers={**H, "Content-Type": "image/png"}, content=PNG)
        assert r.status_code == 200 and r.json()["floors_approved"] == 1
        detail = client.get(f"/api/cases/{case['id']}", headers=H).json()
        assert detail["case"]["plan_facts"]["floors_approved"] == 1 and detail["plan_url"]
        assert any(e["type"] == "plan_uploaded" for e in detail["events"])


def test_copilot_answers_from_lender_data_only(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        _case_with_visit(client, tmp_path)
        assert client.post("/api/copilot", headers=H, json={"question": "  "}).status_code == 400
        mine = client.post("/api/copilot", headers=H, json={"question": "How many loans?"}).json()["answer"]
        theirs = client.post("/api/copilot", headers=OTHER, json={"question": "How many loans?"}).json()["answer"]
        assert "1 loans" in mine and "0 loans" in theirs


def test_report_link_is_signed_and_expires(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        _, visit = _case_with_visit(client, tmp_path)
        assert client.post(f"/api/visits/{visit['id']}/report-link", headers=OTHER).status_code == 404
        url = client.post(f"/api/visits/{visit['id']}/report-link", headers=H).json()["url"]
        page = client.get(url)
        assert page.status_code == 200 and "Site visit report" in page.text and "Sunita Devi" in page.text
        assert client.get(url.replace("sig=", "sig=0")).status_code == 403


def test_analytics_has_chart_days_and_money(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        _case_with_visit(client, tmp_path)
        a = client.get("/api/analytics?days=30", headers=H).json()
        assert len(a["days"]) == 30 and sum(d["review"] + d["release"] + d["hold"] for d in a["days"]) == 1
        assert a["sanctioned"] == 1000000.0 and a["released"] == 0


def test_reanalyze_refuses_while_running_and_pubsub_never_redoes_work(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        _, visit = _case_with_visit(client, tmp_path)
        envelope = {"message": {"data": base64.b64encode(json.dumps({"visit_id": visit["id"]}).encode()).decode()}}
        assert client.post("/internal/tasks/analyze?secret=wrong", json=envelope).status_code == 403
        r = client.post("/internal/tasks/analyze?secret=task-secret", json=envelope)
        assert r.status_code == 200
        events = client.get(f"/api/cases/{visit['case_id']}", headers=H).json()["events"]
        assert sum(e["type"] == "analysis_started" for e in events) == 1  # duplicate delivery was skipped
        repo = client.app.state.repo
        v = repo.get_visit(visit["id"])
        v.status = "analyzing"
        repo.save_visit(v)
        assert client.post(f"/api/visits/{visit['id']}/reanalyze", headers=H).status_code == 409


def test_failed_task_is_acknowledged_so_pubsub_does_not_retry(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        _, visit = _case_with_visit(client, tmp_path)
        repo = client.app.state.repo
        v = repo.get_visit(visit["id"])
        v.status, v.video_key = "uploaded", "missing.mp4"
        repo.save_visit(v)
        envelope = {"message": {"data": base64.b64encode(json.dumps({"visit_id": visit["id"]}).encode()).decode()}}
        r = client.post("/internal/tasks/analyze?secret=task-secret", json=envelope)
        assert r.status_code == 200 and r.json()["status"] == "failed"
        assert repo.get_visit(visit["id"]).status == "failed"


def test_decisions_stream_to_analytics_and_signed_webhook(tmp_path, monkeypatch):
    import app.integrations as integ
    from app.integrations import sign_payload, verify_payload

    sent = []

    async def fake_send(settings, payload):
        sent.append(payload["event"])
        return True, "HTTP 200"

    monkeypatch.setattr(integ, "send_webhook", fake_send)
    app = _app(tmp_path)
    with TestClient(app) as client:
        client.app.state.settings.webhook_url = "http://loan-system.test/hook"
        _, visit = _case_with_visit(client, tmp_path)
        client.post(f"/api/visits/{visit['id']}/review", headers=H,
                    json={"reviewer": "Er. Roy", "outcome": "release", "note": "ok", "set_anchor": True})
        rows = (tmp_path / "data" / "exports" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        assert [json.loads(r)["event"] for r in rows] == ["visit.decided", "visit.reviewed"]
        assert sent == ["visit.decided", "visit.reviewed"]
        events = client.get(f"/api/cases/{visit['case_id']}", headers=H).json()["events"]
        assert sum(e["type"] == "webhook_sent" for e in events) == 2
        body = b'{"case_id":"c","visit_id":"v","event":"visit.decided","outcome":"release"}'
        assert verify_payload("s", body, sign_payload("s", body)) and not verify_payload("s", body, "sha256=0")
        bad = client.post("/internal/lender-system/webhook", content=body, headers={"X-Nirmaan-Signature": "x"})
        assert bad.status_code == 401


def test_borrower_sees_engineer_outcome_after_review():
    from types import SimpleNamespace
    from app.main import _borrower_message

    waiting = SimpleNamespace(review=None, borrower_message="An engineer will check soon")
    assert _borrower_message(waiting, "bn") == "An engineer will check soon"
    released = SimpleNamespace(review=SimpleNamespace(outcome="release"), borrower_message="An engineer will check soon")
    assert "কিস্তি" in _borrower_message(released, "bn")
    assert "released" in _borrower_message(released, "en")


def test_wrong_lender_keys_are_rate_limited(tmp_path):
    from app import security

    security._FAILED.clear()
    with TestClient(_app(tmp_path)) as client:
        codes = [client.get("/api/stats", headers={"X-Lender-Key": f"guess-{i}"}).status_code for i in range(22)]
    assert codes[0] == 401 and codes[-1] == 429
    security._FAILED.clear()
