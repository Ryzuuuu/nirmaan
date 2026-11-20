"""Phase 4 — End-to-end journey through the HTTP API with MockAI and inline tasks."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.ai import MockAI
from app.config import Settings
from app.main import create_app


def _make_video(path: Path, seed_offset: int = 0) -> bytes:
    """Generates a deterministic 2.5s MP4 video whose frames have good brightness and texture."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (200, 150))
    rng = np.random.default_rng(100 + seed_offset)
    for idx in range(25):
        frame = np.full((150, 200, 3), 120, dtype=np.uint8)
        # Add high-contrast edges so Laplacian variance > 40 (not blurry) and mean > 45 (not dark)
        cv2.rectangle(frame, (20, 20), (180, 130), (60, 80, 170), -1)
        for y in range(25, 125, 15):
            cv2.line(frame, (20, y), (180, y), (220, 220, 220), 2)
        cv2.putText(
            frame,
            f"F{seed_offset}-{idx}",
            (40 + (idx % 5) * 4, 80),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (250, 250, 250),
            2,
        )
        noise = rng.integers(0, 15, size=frame.shape, dtype=np.uint8)
        frame = cv2.add(frame, noise)
        out.write(frame)
    out.release()
    return path.read_bytes()


def _submit_capture(client: TestClient, capture_url: str, video_bytes: bytes, lat: float = 19.076, lng: float = 72.877):
    token = capture_url.rsplit("/c/", 1)[-1]
    r_info = client.get(f"/api/capture/{token}")
    assert r_info.status_code == 200

    r_start = client.post(f"/api/capture/{token}/start")
    assert r_start.status_code == 200
    assert len(r_start.json()["challenge_code"]) == 3

    r_up = client.post(f"/api/capture/{token}/upload-target")
    assert r_up.status_code == 200

    r_put = client.put(
        f"/api/capture/{token}/video",
        content=video_bytes,
        headers={"Content-Type": "video/mp4"},
    )
    assert r_put.status_code == 200

    r_done = client.post(
        f"/api/capture/{token}/complete",
        json={"lat": lat, "lng": lng},
    )
    assert r_done.status_code == 200


def test_full_lender_and_borrower_journey(tmp_path):
    settings = Settings(
        backend="local",
        use_vertex=False,
        gemini_api_key="",
        data_dir=tmp_path / "data",
        signing_secret="flow-test-secret-key-32-bytes",
        task_mode="inline",
        public_base_url="http://testserver",
        lender_keys="demo:demo-lender-key,other:other-lender-key",
    )
    mock_ai = MockAI()
    app = create_app(custom_settings=settings, custom_ai=mock_ai)

    video1_bytes = _make_video(tmp_path / "v1.mp4", seed_offset=1)
    video2_bytes = _make_video(tmp_path / "v2.mp4", seed_offset=2)

    headers_demo = {"X-Lender-Key": "demo-lender-key"}
    headers_other = {"X-Lender-Key": "other-lender-key"}

    with TestClient(app) as client:
        # 1. Auth required
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/cases").status_code == 401
        assert client.get("/api/stats").status_code == 401

        r_me = client.get("/api/me", headers=headers_demo)
        assert r_me.status_code == 200
        assert r_me.json() == {"lender_id": "demo", "ai": "mock"}

        r_skill = client.get("/api/skills/lender-default", headers=headers_demo)
        assert r_skill.status_code == 200
        assert r_skill.json()["id"] == "lender-default"
        assert len(r_skill.json()["stages"]) == 7

        # 2. Create case for demo lender
        r_case = client.post(
            "/api/cases",
            headers=headers_demo,
            json={
                "borrower_name": "Kiran Patel",
                "loan_ref": "HL-FLOW-001",
                "address": "Plot 12, Ahmedabad",
                "plot_lat": 19.076,
                "plot_lng": 72.877,
                "language": "hi",
                "sanctioned_amount": 1000000.0,
            },
        )
        assert r_case.status_code == 200
        case_id = r_case.json()["id"]

        # 3. Request first visit (S2) -> first visit goes to engineer review
        mock_ai.stage = "S2"
        mock_ai.genuine = True
        r_v1 = client.post(
            f"/api/cases/{case_id}/visits",
            headers=headers_demo,
            json={"required_stage": "S2", "instalment": 1},
        )
        assert r_v1.status_code == 200
        v1_data = r_v1.json()
        v1_id = v1_data["id"]
        assert "token" not in v1_data
        assert "/c/" in v1_data["capture_url"]

        _submit_capture(client, v1_data["capture_url"], video1_bytes)

        r_v1_detail = client.get(f"/api/visits/{v1_id}", headers=headers_demo)
        assert r_v1_detail.status_code == 200
        v1_decided = r_v1_detail.json()
        assert "token" not in v1_decided
        assert v1_decided["status"] == "decided"
        assert v1_decided["decision"]["outcome"] == "review"
        assert v1_decided["video_url"] and "sig=" in v1_decided["video_url"]
        assert len(v1_decided["evidence"]) >= 1
        assert "sig=" in v1_decided["evidence"][0]["url"]
        assert "sig=" in v1_decided["evidence"][0]["annotated_url"]

        # 4. Engineer releases and sets anchor -> ledger shows released stages
        r_rev = client.post(
            f"/api/visits/{v1_id}/review",
            headers=headers_demo,
            json={
                "reviewer": "Eng. Deshmukh",
                "outcome": "release",
                "note": "Plinth verified on site, setting anchor",
                "set_anchor": True,
            },
        )
        assert r_rev.status_code == 200
        rev_data = r_rev.json()
        assert rev_data["status"] == "reviewed"
        assert rev_data["decision"]["outcome"] == "release"
        assert rev_data["decision"]["decided_by"] == "engineer"

        r_detail = client.get(f"/api/cases/{case_id}", headers=headers_demo)
        assert r_detail.status_code == 200
        detail = r_detail.json()
        assert detail["case"]["anchor_visit_id"] == v1_id
        assert detail["case"]["current_stage"] == "S2"
        assert detail["anchor"]["id"] == v1_id
        assert "token" not in detail["anchor"]

        lg = detail["ledger"]
        released_stages = [row["stage"] for row in lg["rows"] if row["status"] == "released"]
        assert released_stages == ["S1", "S2"]
        assert lg["released_pct"] == 30
        assert lg["released_amount"] == 300000.0

        # 5. A screen fake is caught
        mock_ai.stage = "S3"
        mock_ai.genuine = False
        r_v2 = client.post(
            f"/api/cases/{case_id}/visits",
            headers=headers_demo,
            json={"required_stage": "S3", "instalment": 2},
        )
        v2_data = r_v2.json()
        v2_id = v2_data["id"]
        _submit_capture(client, v2_data["capture_url"], video2_bytes)

        v2_decided = client.get(f"/api/visits/{v2_id}", headers=headers_demo).json()
        assert v2_decided["decision"]["outcome"] == "review"
        checks_v2 = {c["name"]: c["status"] for c in v2_decided["decision"]["checks"]}
        assert checks_v2["Genuine capture"] == "fail"

        # 6. A re-sent video is caught as reused footage
        mock_ai.stage = "S3"
        mock_ai.genuine = True
        r_v3 = client.post(
            f"/api/cases/{case_id}/visits",
            headers=headers_demo,
            json={"required_stage": "S3", "instalment": 2},
        )
        v3_data = r_v3.json()
        v3_id = v3_data["id"]
        # Re-send the exact video1_bytes from visit 1
        _submit_capture(client, v3_data["capture_url"], video1_bytes)

        v3_decided = client.get(f"/api/visits/{v3_id}", headers=headers_demo).json()
        assert v3_decided["decision"]["outcome"] == "review"
        checks_v3 = {c["name"]: c["status"] for c in v3_decided["decision"]["checks"]}
        assert checks_v3["Fresh footage"] == "fail"

        # 7. One lender cannot see another lender's case or visits
        r_other_cases = client.get("/api/cases", headers=headers_other)
        assert r_other_cases.status_code == 200
        assert r_other_cases.json() == []

        assert client.get(f"/api/cases/{case_id}", headers=headers_other).status_code == 404
        assert client.get(f"/api/visits/{v1_id}", headers=headers_other).status_code == 404
        assert (
            client.post(
                f"/api/visits/{v1_id}/review",
                headers=headers_other,
                json={"reviewer": "Intruder", "outcome": "release"},
            ).status_code
            == 404
        )

        # 8. Internal Pub/Sub push route checks secret and processes envelope
        import base64, json as _json

        envelope = {
            "message": {
                "data": base64.b64encode(_json.dumps({"visit_id": v1_id}).encode("utf-8")).decode("ascii"),
                "messageId": "msg-1",
            },
            "subscription": "projects/nirmaan-prod-541ffe/subscriptions/nirmaan-analyze-push",
        }
        assert client.post("/internal/tasks/analyze?secret=wrong", json=envelope).status_code == 403
        r_push = client.post(f"/internal/tasks/analyze?secret={settings.task_secret}", json=envelope)
        assert r_push.status_code == 200
        assert r_push.json()["status"] == "ok"
        assert r_push.json()["visit_id"] == v1_id
