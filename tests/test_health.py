from __future__ import annotations

from fastapi.testclient import TestClient

from app.ai import MockAI
from app.config import Settings
from app.main import create_app


def test_health_endpoints(tmp_path):
    settings = Settings(
        backend="local",
        use_vertex=False,
        gemini_api_key="",
        data_dir=tmp_path / "data",
        signing_secret="test-secret",
        task_mode="inline",
    )
    test_app = create_app(custom_settings=settings, custom_ai=MockAI())
    with TestClient(test_app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["backend"] == "local"
        assert data["mode"] == "local"

        resp_z = client.get("/healthz")
        assert resp_z.status_code == 200
        assert resp_z.json() == {"status": "ok"}


def test_parse_lender_keys_maps_key_to_lender_id(tmp_path):
    settings = Settings(
        backend="local",
        use_vertex=False,
        gemini_api_key="",
        data_dir=tmp_path / "data",
        lender_keys="demo:demo-lender-key,alpha:alpha-secret-key",
    )
    assert settings.lender_keys == {
        "demo-lender-key": "demo",
        "alpha-secret-key": "alpha",
    }

    test_app = create_app(custom_settings=settings, custom_ai=MockAI())
    with TestClient(test_app) as client:
        r = client.get("/api/me", headers={"X-Lender-Key": "demo-lender-key"})
        assert r.status_code == 200
        assert r.json()["lender_id"] == "demo"
        assert r.json()["ai"] == "mock"
