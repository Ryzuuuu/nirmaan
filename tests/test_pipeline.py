from __future__ import annotations

from pathlib import Path
import pytest
import numpy as np
import cv2

from app.ai import MockAI
from app.blobs import LocalBlobStore
from app.config import Settings
from app.frames import (
    label_frame,
    local_embedding,
    nearest_frame,
    parse_ts,
    recompress,
    sample_video,
    to_jpeg,
)
from app.models import Case, Geo, Review, Visit, now
from app.pipeline import Services, analyze_visit, apply_review
from app.store import SQLiteRepo


def test_frames_utilities(tmp_path):
    # parse_ts
    assert parse_ts("01:23") == 83.0
    assert parse_ts("00:05") == 5.0
    assert parse_ts(12.5) == 12.5

    # synthetic frame and encoding
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    jpg = to_jpeg(img, quality=80)
    assert len(jpg) > 0

    recomp = recompress(jpg, max_dim=50, quality=75)
    assert len(recomp) > 0

    labeled = label_frame(jpg, label="Test Label", element="Wall")
    assert len(labeled) > 0

    emb = local_embedding(jpg, dims=768)
    assert len(emb) == 768
    norm = sum(x * x for x in emb)
    assert 0.99 <= norm <= 1.01

    # synthetic video for sample_video
    video_file = tmp_path / "dummy.mp4"
    out = cv2.VideoWriter(str(video_file), cv2.VideoWriter_fourcc(*"mp4v"), 10, (100, 100))
    for i in range(25):  # 2.5 seconds
        frame = np.full((100, 100, 3), fill_value=i * 10, dtype=np.uint8)
        out.write(frame)
    out.release()

    sampled, quality = sample_video(video_file, target_fps=1.0)
    assert len(sampled) >= 2
    assert quality.frames_sampled >= 2
    assert quality.duration_s >= 2.0

    nearest = nearest_frame(sampled, "00:01")
    assert nearest is not None


def test_local_blob_store(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", signing_secret="test-secret")
    blobs = LocalBlobStore(settings)

    key = blobs.save("test.jpg", b"fake-jpeg-content", mime_type="image/jpeg")
    assert blobs.exists(key)

    data, mime = blobs.get(key)
    assert data == b"fake-jpeg-content"
    assert mime == "image/jpeg"

    url = blobs.signed_url(key, expires_in_s=60)
    assert "sig=" in url
    assert "exp=" in url

    path = blobs.get_path(key)
    assert path is not None and path.is_file()

    assert blobs.delete(key) is True
    assert not blobs.exists(key)


def test_pipeline_analyze_and_review(tmp_path):
    async def _run():
        settings = Settings(
            data_dir=tmp_path / "data",
            signing_secret="test-secret",
            task_mode="inline",
            gemini_api_key="",
            use_vertex=False,
        )
        repo = SQLiteRepo(tmp_path / "test.db")
        blobs = LocalBlobStore(settings)
        ai = MockAI()
        services = Services(settings=settings, repo=repo, blobs=blobs, ai=ai)

        # Create dummy video
        video_file = tmp_path / "visit_video.mp4"
        out = cv2.VideoWriter(str(video_file), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
        for i in range(20):
            out.write(np.full((120, 160, 3), 120, dtype=np.uint8))
        out.release()

        video_key = blobs.save("v1.mp4", video_file.read_bytes(), mime_type="video/mp4")

        # Setup Case and Visit
        case = Case(
            id="c1",
            lender_id="lender-default",
            borrower_name="Sunita Devi",
            loan_ref="HL-TEST-01",
            plot_lat=19.076,
            plot_lng=72.877,
            language="hi",
        )
        repo.save_case(case)

        visit = Visit(
            id="v1",
            case_id="c1",
            lender_id="lender-default",
            token="tok1",
            token_expires_at=now(),
            challenge_code="542",
            required_stage="S3",
            video_key=video_key,
            video_mime="video/mp4",
            geo=Geo(lat=19.0761, lng=72.8771),
        )
        repo.save_visit(visit)

        # Run analyze_visit
        res = await analyze_visit(services, "v1", "c1")
        assert res.status == "decided"
        assert res.decision is not None
        assert res.judge is not None
        assert res.sceptic is not None
        assert res.precheck is not None
        assert len(res.evidence) > 0
        assert res.borrower_message is not None
        assert "total" in res.timings

        # Run apply_review
        rev = Review(
            reviewer="Engineer Verma",
            outcome="release",
            note="Anchor confirmed on site",
            set_anchor=True,
        )
        reviewed_visit = apply_review(services, "v1", rev, actor="Engineer Verma")
        assert reviewed_visit.status == "reviewed"
        assert reviewed_visit.review.reviewer == "Engineer Verma"

        # Case anchor and stage updated
        updated_case = repo.get_case("c1")
        assert updated_case.anchor_visit_id == "v1"

        # Lesson recorded
        lessons = repo.recent_lessons("lender-default")
        assert len(lessons) >= 1
        assert lessons[0].engineer_outcome == "release"

        # Dossier and per-step timings verified
        assert res.dossier is not None
        step_names = [s.step for s in res.dossier.steps]
        for expected_step in ("quality", "judge", "sceptic", "precheck", "embeddings", "match", "decision", "borrower_message"):
            assert expected_step in step_names
            assert expected_step in res.timings or expected_step == "quality"

    import asyncio
    asyncio.run(_run())


def test_router_429_retries_twice_with_3s_8s_backoff_and_60s_cooldown(monkeypatch, caplog):
    import asyncio
    import logging
    from app.ai import GeminiAI

    settings = Settings(gemini_api_key="dummy-key", use_vertex=False, cooldown=60.0)
    ai = GeminiAI(settings)

    sleeps: list[float] = []

    async def _fake_sleep(delay: float):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)

    attempts_by_model: dict[str, int] = {}

    class _DummyResp:
        text = "ok"
        usage_metadata = None

    async def _client_fn(model: str):
        attempts_by_model[model] = attempts_by_model.get(model, 0) + 1
        if model == "gemini-4-argon":
            raise RuntimeError("429 RESOURCE_EXHAUSTED: Resource exhausted")
        return _DummyResp()

    with caplog.at_level(logging.INFO, logger="nirmaan.ai"):
        resp, usage = asyncio.run(
            ai._execute_with_router(["gemini-4-argon", "gemini-3.8-flash"], _client_fn, "judge")
        )

    assert usage["model"] == "gemini-3.8-flash"
    # Initial try + 2 retries = 3 attempts on gemini-4-argon before moving on
    assert attempts_by_model["gemini-4-argon"] == 3
    assert attempts_by_model["gemini-3.8-flash"] == 1
    assert len(sleeps) == 2
    assert 3.0 <= sleeps[0] <= 3.6
    assert 8.0 <= sleeps[1] <= 8.6
    # Cooldown is 60s
    assert "gemini-4-argon" in ai._cooldowns
    rem = ai._cooldowns["gemini-4-argon"] - __import__("time").time()
    assert 55.0 <= rem <= 61.0
    # One-line log per attempt
    assert any("step=judge model=gemini-4-argon attempt=1 outcome=429" in r.message for r in caplog.records)
    assert any("step=judge model=gemini-3.8-flash attempt=1 outcome=ok" in r.message for r in caplog.records)


def test_argon_health_probe_promotes_and_demotes_for_15_minutes(monkeypatch, caplog):
    import asyncio
    import logging
    import time
    from app.ai import GeminiAI

    settings = Settings(gemini_api_key="dummy-key", use_vertex=False)
    assert settings.model_judge_chain[0] == "gemini-3.8-flash"
    assert settings.model_judge_chain[1] == "gemini-4-argon"
    assert settings.model_sceptic_chain[0] == "gemini-3.8-flash"
    assert settings.model_sceptic_chain[1] == "gemini-4-argon"

    ai = GeminiAI(settings)

    async def _fast_sleep(_delay: float):
        pass

    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    should_succeed = False

    class _OkResp:
        text = "OK"
        usage_metadata = None

    async def _fake_generate(model: str, contents=None, config=None):
        if not should_succeed:
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return _OkResp()

    monkeypatch.setattr(ai.primary_client.aio.models, "generate_content", _fake_generate)

    with caplog.at_level(logging.INFO, logger="nirmaan.ai"):
        # 1. Probe fails with 429 -> 15 min (900s) cooldown, gemini-3.8-flash stays first
        ok1 = asyncio.run(ai.probe_argon())
        assert ok1 is False
        rem = ai._cooldowns["gemini-4-argon"] - time.time()
        assert 890.0 <= rem <= 905.0
        assert settings.model_judge_chain[0] == "gemini-3.8-flash"

        # 2. Probe succeeds -> Argon promoted to first in both chains, cooldown cleared
        should_succeed = True
        ok2 = asyncio.run(ai.probe_argon())
        assert ok2 is True
        assert "gemini-4-argon" not in ai._cooldowns
        assert settings.model_judge_chain[0] == "gemini-4-argon"
        assert settings.model_sceptic_chain[0] == "gemini-4-argon"

    assert any("probe model=gemini-4-argon outcome=429_cooldown_15m" in r.message for r in caplog.records)
    assert any("probe model=gemini-4-argon outcome=ok" in r.message for r in caplog.records)


def test_gemma_structured_validation_retries_once_on_invalid_json():
    import asyncio
    from app.ai import GeminiAI
    from app.models import PreCheck

    settings = Settings(gemini_api_key="dummy-key", use_vertex=False)
    ai = GeminiAI(settings)
    assert "gemini-4-carbon" not in settings.model_second_opinion_chain
    assert settings.model_second_opinion == "gemma-4-31b-it"

    calls: list[str] = []

    class _FakeResp:
        def __init__(self, text: str):
            self.text = text
            self.usage_metadata = None

    async def _fake_router(chain, client_fn, description="request"):
        calls.append(description)
        if len(calls) == 1:
            # First reply has invalid types / missing required boolean fields
            return _FakeResp('{"building_visible": "not_a_bool", "wrong": 123}'), {
                "model": chain[0],
                "input_tokens": 10,
                "output_tokens": 5,
                "total_tokens": 15,
            }
        return _FakeResp(
            '{"building_visible": true, "real_photo": true, "framing_ok": true, "note": "Fixed after validation error"}'
        ), {
            "model": chain[0],
            "input_tokens": 15,
            "output_tokens": 10,
            "total_tokens": 25,
        }

    ai._execute_with_router = _fake_router  # type: ignore[method-assign]

    res, usage = asyncio.run(
        ai._call_gemma_structured(
            chain=["gemma-4-31b-it"],
            keyframes=[b"fake_jpg"],
            prompt="Check frame",
            schema_cls=PreCheck,
            step_name="gemma_precheck",
        )
    )
    assert isinstance(res, PreCheck)
    assert res.note == "Fixed after validation error"
    assert calls == ["gemma_precheck", "gemma_precheck_retry"]
    assert usage["total_tokens"] == 40


def test_independent_second_opinion_and_early_decided_save(tmp_path):
    import asyncio

    async def _run():
        settings = Settings(
            data_dir=tmp_path / "data",
            signing_secret="test-secret",
            task_mode="inline",
            gemini_api_key="",
            use_vertex=False,
        )
        repo = SQLiteRepo(tmp_path / "test_so.db")
        blobs = LocalBlobStore(settings)
        ai = MockAI()
        # Put judge confidence in the second opinion band [0.55, 0.85]
        ai.confidence = 0.75
        ai.stage = "S3"
        ai.second_opinion_stage = "S3"

        saved_snapshots: list[tuple[str, bool, int]] = []
        orig_save = repo.save_visit

        def _spy_save(v: Visit):
            saved_snapshots.append((v.status, v.borrower_message is not None, len(v.evidence)))
            return orig_save(v)

        repo.save_visit = _spy_save  # type: ignore[method-assign]

        services = Services(settings=settings, repo=repo, blobs=blobs, ai=ai)

        video_file = tmp_path / "visit_so.mp4"
        out = cv2.VideoWriter(str(video_file), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
        for _ in range(25):
            out.write(np.full((120, 160, 3), 120, dtype=np.uint8))
        out.release()
        video_key = blobs.save("v_so.mp4", video_file.read_bytes(), mime_type="video/mp4")

        case = Case(
            id="c_so",
            lender_id="lender-default",
            borrower_name="Meera Nair",
            loan_ref="HL-SO-01",
            language="hi",
        )
        repo.save_case(case)
        visit = Visit(
            id="v_so",
            case_id="c_so",
            lender_id="lender-default",
            token="tok_so",
            token_expires_at=now(),
            challenge_code="542",
            required_stage="S3",
            video_key=video_key,
            video_mime="video/mp4",
        )
        orig_save(visit)

        res = await analyze_visit(services, "v_so", "c_so")
        assert res.second_opinion is not None
        assert res.second_opinion.stage == "S3"
        so_step = res.dossier.get_step("second_opinion")
        assert so_step is not None and so_step.ok is True
        assert so_step.model == "gemma-4-31b-it"
        # First 'decided' save occurred BEFORE borrower_message was generated
        decided_saves = [s for s in saved_snapshots if s[0] == "decided"]
        assert len(decided_saves) == 2
        assert decided_saves[0][1] is False  # borrower_message not set yet on first decided save
        assert decided_saves[1][1] is True   # borrower_message set on final save
        assert len(res.evidence) <= 2

    asyncio.run(_run())
