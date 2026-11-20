from __future__ import annotations

import pytest

from app.decision import DecisionInputs, decide, haversine_m, set_similarity
from app.models import (
    Geo,
    JudgeResult,
    MatchResult,
    PreCheck,
    Quality,
    SceptoResult,
    SceptoSignal,
    ViewsPresent,
)
from app.skills import Policy


def make_clean_inputs() -> tuple[DecisionInputs, Policy]:
    """Returns valid, passing inputs for a clean release test."""
    views = ViewsPresent(
        front=True,
        sides=True,
        top=True,
        inside_ceiling=True,
        landmark=True,
    )
    judge = JudgeResult(
        stage="S3",
        floors_visible=1,
        confidence=0.92,
        evidence=[],
        views_present=views,
        challenge_code_read="542",
        advisory_observations=[],
        missing_for_next_stage=[],
    )
    sceptic = SceptoResult(
        genuine=True,
        signals=[],
        code_seen="542",
        confidence=0.95,
    )
    match = MatchResult(
        anchor_similarity=0.88,
        max_previous_similarity=0.88,
        previous_visit_id="v_anchor",
        distance_m=12.0,
    )
    quality = Quality(
        duration_s=120.0,
        frames_sampled=120,
        dark_ratio=0.05,
        blurry_ratio=0.10,
    )
    precheck = PreCheck(
        building_visible=True,
        real_photo=True,
        framing_ok=True,
    )
    inp = DecisionInputs(
        required_stage="S3",
        judge=judge,
        second_opinion=None,
        sceptic=sceptic,
        challenge_code="542",
        match=match,
        quality=quality,
        has_anchor=True,
        plan_floors=1,
        precheck=precheck,
        geo_shared=True,
    )
    policy = Policy()
    return inp, policy


def test_clean_release():
    inp, policy = make_clean_inputs()
    decision = decide(inp, policy)
    assert decision.outcome == "release"
    assert decision.stage == "S3"
    assert decision.confidence >= 0.85
    assert decision.decided_by == "engine"
    assert not any(c.status in ("fail", "warn") for c in decision.checks)


def test_hold():
    inp, policy = make_clean_inputs()
    inp.judge.stage = "S2"
    inp.judge.confidence = 0.90
    inp.judge.missing_for_next_stage = ["Lintel beam not yet cast"]

    decision = decide(inp, policy)
    assert decision.outcome == "hold"
    assert decision.stage == "S2"
    assert any("does not meet required" in r for r in decision.reasons)
    assert any("Lintel beam" in r for r in decision.reasons)


def test_low_confidence():
    inp, policy = make_clean_inputs()
    inp.judge.confidence = 0.70

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("confidence" in r.lower() for r in decision.reasons)


def test_screen_fake():
    inp, policy = make_clean_inputs()
    inp.sceptic = SceptoResult(
        genuine=False,
        signals=[
            SceptoSignal(
                timestamp="00:14",
                description="Pixel grid and moire pattern detected on display surface",
            )
        ],
        confidence=0.94,
    )

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("pixel grid" in r.lower() for r in decision.reasons)


def test_wrong_code():
    inp, policy = make_clean_inputs()
    inp.judge.challenge_code_read = "999"
    inp.sceptic.code_seen = "999"

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("wrong challenge code" in r.lower() for r in decision.reasons)


def test_missing_code():
    inp, policy = make_clean_inputs()
    inp.judge.challenge_code_read = None
    inp.sceptic.code_seen = None

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("missing" in r.lower() for r in decision.reasons)


def test_reused_footage():
    inp, policy = make_clean_inputs()
    inp.match.max_previous_similarity = 0.995
    inp.match.previous_visit_id = "v_earlier"

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("reused footage" in r.lower() for r in decision.reasons)


def test_different_house():
    inp, policy = make_clean_inputs()
    inp.match.anchor_similarity = 0.65

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("different house" in r.lower() for r in decision.reasons)


def test_far_from_plot():
    inp, policy = make_clean_inputs()
    inp.match.distance_m = 500.0

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("far from plot" in r.lower() for r in decision.reasons)


def test_no_plot_pin():
    inp, policy = make_clean_inputs()
    inp.match.distance_m = None
    inp.geo_shared = True

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    loc_check = next(c for c in decision.checks if c.name == "Location")
    assert loc_check.status == "warn"
    assert "No plot pin on this loan to compare with" in loc_check.detail


def test_phone_did_not_share_location():
    inp, policy = make_clean_inputs()
    inp.match.distance_m = None
    inp.geo_shared = False

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    loc_check = next(c for c in decision.checks if c.name == "Location")
    assert loc_check.status == "warn"
    assert "The phone did not share its location" in loc_check.detail


def test_first_visit():
    inp, policy = make_clean_inputs()
    inp.has_anchor = False
    inp.match.anchor_similarity = None

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("first visit" in r.lower() for r in decision.reasons)


def test_missing_view():
    inp, policy = make_clean_inputs()
    inp.judge.views_present.landmark = False

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("missing required views" in r.lower() for r in decision.reasons)


def test_extra_floor_beyond_plan():
    inp, policy = make_clean_inputs()
    inp.judge.floors_visible = 2
    inp.plan_floors = 1

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("extra floor beyond plan" in r.lower() for r in decision.reasons)


def test_gemma_doubt():
    inp, policy = make_clean_inputs()
    inp.precheck = PreCheck(
        building_visible=True,
        real_photo=False,
        framing_ok=True,
        note="Suspected architectural 3D render",
    )

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert any("pre-check advisory" in r.lower() for r in decision.reasons)


def test_gemma_precheck_did_not_run_warns():
    inp, policy = make_clean_inputs()
    inp.precheck = None

    decision = decide(inp, policy)
    pc_check = next(c for c in decision.checks if c.name == "Gemma pre-check")
    assert pc_check.status == "warn"
    assert pc_check.detail == "Pre-check did not run"
    assert decision.outcome == "review"


def test_disagreeing_second_opinion():
    inp, policy = make_clean_inputs()
    inp.judge.stage = "S4"
    inp.judge.confidence = 0.88

    inp.second_opinion = JudgeResult(
        stage="S2",
        confidence=0.82,
        floors_visible=1,
        evidence=[],
        views_present=inp.judge.views_present,
        advisory_observations=[],
        missing_for_next_stage=[],
    )

    decision = decide(inp, policy)
    assert decision.outcome == "review"
    assert decision.stage == "S2"
    assert any("disagreement" in r.lower() for r in decision.reasons)


def test_missing_independent_second_opinion_in_band_warns_and_reviews():
    inp, policy = make_clean_inputs()
    # 0.85 is inside the second opinion band [0.55, 0.85] and meets release_confidence 0.85
    inp.judge.confidence = 0.85
    inp.second_opinion = None

    decision = decide(inp, policy)
    so_check = next(c for c in decision.checks if c.name == "Second opinion")
    assert so_check.status == "warn"
    assert "independent second opinion" in so_check.detail.lower()
    assert decision.outcome == "review"
    assert any("second opinion" in r.lower() for r in decision.reasons)


def test_same_evidence_gives_same_answer():
    inp, policy = make_clean_inputs()
    d1 = decide(inp, policy)
    d2 = decide(inp, policy)
    assert d1.model_dump() == d2.model_dump()


def test_haversine_m():
    geo = Geo(lat=19.0760, lng=72.8777)
    d1 = haversine_m(geo, 19.07605, 72.87775)
    d2 = haversine_m(19.0760, 72.8777, 19.07605, 72.87775)
    assert 5 < d1 < 15
    assert abs(d1 - d2) < 0.001


def test_set_similarity():
    # identical [[1, 0], [0, 1]] gives 1.0
    vecs = [[1.0, 0.0], [0.0, 1.0]]
    assert set_similarity(vecs, vecs) == 1.0

    # empty input returns 0.0
    assert set_similarity([], vecs) == 0.0
    assert set_similarity(vecs, []) == 0.0
    assert set_similarity([], []) == 0.0

    # different vector lengths return 0.0
    assert set_similarity([[1.0, 0.0]], [[1.0, 0.0, 0.0]]) == 0.0
    assert set_similarity([[1.0, 0.0], [1.0]], [[1.0, 0.0]]) == 0.0
