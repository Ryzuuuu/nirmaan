from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from app.models import (
    STAGES,
    Check,
    Decision,
    Geo,
    JudgeResult,
    MatchResult,
    PreCheck,
    Quality,
    SceptoResult,
    StageCode,
    VisitDossier,
    stage_index,
)
from app.skills import Policy


@dataclass
class DecisionInputs:
    required_stage: StageCode | str
    judge: JudgeResult
    second_opinion: JudgeResult | None = None
    sceptic: SceptoResult | None = None
    challenge_code: str = ""
    match: MatchResult | None = None
    quality: Quality | None = None
    has_anchor: bool = False
    plan_floors: int | None = None
    precheck: PreCheck | None = None
    geo_shared: bool = False

    @classmethod
    def from_dossier(cls, dossier: VisitDossier) -> "DecisionInputs":
        judge = dossier.get_output("judge", JudgeResult)
        if judge is None:
            raise ValueError("Dossier is missing valid judge output")
        return cls(
            required_stage=dossier.required_stage,
            judge=judge,
            second_opinion=dossier.get_output("second_opinion", JudgeResult),
            sceptic=dossier.get_output("sceptic", SceptoResult),
            challenge_code=dossier.challenge_code,
            match=dossier.get_output("match", MatchResult),
            quality=dossier.get_output("quality", Quality),
            has_anchor=dossier.has_anchor,
            plan_floors=dossier.plan_floors,
            precheck=dossier.get_output("precheck", PreCheck),
            geo_shared=dossier.geo_shared,
        )


def haversine_m(
    geo_or_lat1: Geo | float,
    lng1_or_lat2: float | None = None,
    lat2_or_lng2: float | None = None,
    lng2: float | None = None,
) -> float:
    """Computes great-circle distance between two GPS coordinates in meters.
    Supports either (geo, plot_lat, plot_lng) or (lat1, lon1, lat2, lon2).
    """
    if isinstance(geo_or_lat1, Geo):
        lat1 = geo_or_lat1.lat
        lon1 = geo_or_lat1.lng
        lat2 = float(lng1_or_lat2 or 0.0)
        lon2 = float(lat2_or_lng2 or 0.0)
    else:
        lat1 = float(geo_or_lat1)
        lon1 = float(lng1_or_lat2 or 0.0)
        lat2 = float(lat2_or_lng2 or 0.0)
        lon2 = float(lng2 or 0.0)

    r = 6371000.0  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def cosine(u: Sequence[float], v: Sequence[float]) -> float:
    """Computes cosine similarity between two 1D numeric vectors."""
    if not u or not v or len(u) != len(v):
        return 0.0
    dot = sum(x * y for x, y in zip(u, v))
    norm_u = math.sqrt(sum(x * x for x in u))
    norm_v = math.sqrt(sum(y * y for y in v))
    if norm_u == 0.0 or norm_v == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_u * norm_v)))


def set_similarity(
    a: Iterable[Sequence[float]] | Sequence[Sequence[float]],
    b: Iterable[Sequence[float]] | Sequence[Sequence[float]],
) -> float:
    """Computes mean best cosine similarity between vectors in a and reference vectors in b.
    For each vector in the new visit (a), take its best cosine similarity against the reference visit's vectors (b),
    then return the mean.
    Empty input or different vector lengths return 0.0.
    """
    list_a = [list(x) for x in a]
    list_b = [list(y) for y in b]
    if not list_a or not list_b:
        return 0.0
    dim = len(list_a[0])
    if dim == 0:
        return 0.0
    for vec in list_a:
        if len(vec) != dim:
            return 0.0
    for vec in list_b:
        if len(vec) != dim:
            return 0.0

    best_sims: list[float] = []
    for u in list_a:
        best = max(cosine(u, v) for v in list_b)
        best_sims.append(best)
    return sum(best_sims) / len(best_sims)


def decide(inp: DecisionInputs | VisitDossier, policy: Policy | None = None) -> Decision:
    """Pure decision function matching the Nirmaan data contract.

    Check names (must be exact):
    - Second opinion
    - Genuine capture
    - Today's code
    - Coverage
    - Capture quality
    - Same house
    - Fresh footage
    - Gemma pre-check
    - Location
    - Approved plan
    - Stage
    - Confidence
    """
    if isinstance(inp, VisitDossier):
        inp = DecisionInputs.from_dossier(inp)
    if policy is None:
        policy = Policy()

    checks: list[Check] = []

    # 1. Second opinion
    in_so_band = policy.second_opinion_above <= inp.judge.confidence <= policy.second_opinion_below
    if inp.second_opinion is not None:
        if inp.second_opinion.stage == inp.judge.stage:
            confidence = max(inp.judge.confidence, inp.second_opinion.confidence)
            effective_stage = inp.judge.stage
            checks.append(
                Check(
                    name="Second opinion",
                    status="pass",
                    detail=f"Second opinion agrees on {effective_stage} (confidence {confidence:.2f})",
                )
            )
        else:
            j_idx = stage_index(inp.judge.stage)
            so_idx = stage_index(inp.second_opinion.stage)
            min_idx = min(j_idx, so_idx)
            effective_stage = STAGES[min_idx] if 0 <= min_idx < len(STAGES) else inp.judge.stage
            confidence = min(inp.judge.confidence, inp.second_opinion.confidence)
            checks.append(
                Check(
                    name="Second opinion",
                    status="fail",
                    detail=(
                        f"Second opinion disagreement: Judge saw {inp.judge.stage} ({inp.judge.confidence:.2f}), "
                        f"second opinion saw {inp.second_opinion.stage} ({inp.second_opinion.confidence:.2f})"
                    ),
                )
            )
    elif in_so_band:
        effective_stage = inp.judge.stage
        confidence = inp.judge.confidence
        checks.append(
            Check(
                name="Second opinion",
                status="warn",
                detail=(
                    f"No independent second opinion model answered for judge confidence "
                    f"{inp.judge.confidence:.2f} in band [{policy.second_opinion_above:.2f}, {policy.second_opinion_below:.2f}]"
                ),
            )
        )
    else:
        effective_stage = inp.judge.stage
        confidence = inp.judge.confidence
        checks.append(
            Check(
                name="Second opinion",
                status="pass",
                detail="No second opinion needed",
            )
        )

    # 2. Genuine capture
    if inp.sceptic is not None:
        if not inp.sceptic.genuine:
            sig = (
                inp.sceptic.signals[0].description
                if inp.sceptic.signals
                else "Screen recording or synthetic artifacts detected"
            )
            checks.append(
                Check(
                    name="Genuine capture",
                    status="fail",
                    detail=sig,
                )
            )
        else:
            checks.append(
                Check(
                    name="Genuine capture",
                    status="pass",
                    detail="Genuine live capture verified",
                )
            )
    else:
        checks.append(
            Check(
                name="Genuine capture",
                status="pass",
                detail="Sceptic analysis not provided",
            )
        )

    # 3. Today's code
    target_code = inp.challenge_code.strip()
    judge_code = (inp.judge.challenge_code_read or "").strip()
    sceptic_code = (inp.sceptic.code_seen or "").strip() if inp.sceptic else ""
    if policy.require_challenge_code:
        if not target_code:
            checks.append(
                Check(
                    name="Today's code",
                    status="fail",
                    detail="Missing challenge code on visit",
                )
            )
        elif judge_code == target_code or sceptic_code == target_code:
            checks.append(
                Check(
                    name="Today's code",
                    status="pass",
                    detail=f"Challenge code {target_code} verified",
                )
            )
        elif not judge_code and not sceptic_code:
            checks.append(
                Check(
                    name="Today's code",
                    status="fail",
                    detail=f"Challenge code {target_code} missing from footage",
                )
            )
        else:
            seen_code = judge_code or sceptic_code
            checks.append(
                Check(
                    name="Today's code",
                    status="fail",
                    detail=f"Wrong challenge code: expected {target_code}, read {seen_code}",
                )
            )
    else:
        checks.append(
            Check(
                name="Today's code",
                status="pass",
                detail="Challenge code check disabled by policy",
            )
        )

    # 4. Coverage
    vp = inp.judge.views_present
    req_views = policy.required_views
    missing_views: list[str] = []
    for v in req_views:
        if hasattr(vp, v):
            present = bool(getattr(vp, v))
        elif isinstance(vp, dict):
            present = bool(vp.get(v, False))
        else:
            present = False
        if not present:
            missing_views.append(v)

    if missing_views:
        checks.append(
            Check(
                name="Coverage",
                status="warn",
                detail=f"Missing required views: {', '.join(missing_views)}",
            )
        )
    else:
        checks.append(
            Check(
                name="Coverage",
                status="pass",
                detail="All required views present",
            )
        )

    # 5. Capture quality
    if inp.quality is not None:
        dark = inp.quality.dark_ratio > policy.max_dark_ratio
        blurry = inp.quality.blurry_ratio > policy.max_blurry_ratio
        if dark and blurry:
            checks.append(
                Check(
                    name="Capture quality",
                    status="warn",
                    detail=(
                        f"Video quality warning: {inp.quality.dark_ratio*100:.0f}% dark frames "
                        f"and {inp.quality.blurry_ratio*100:.0f}% blurry frames"
                    ),
                )
            )
        elif dark:
            checks.append(
                Check(
                    name="Capture quality",
                    status="warn",
                    detail=f"Video quality warning: {inp.quality.dark_ratio*100:.0f}% dark frames",
                )
            )
        elif blurry:
            checks.append(
                Check(
                    name="Capture quality",
                    status="warn",
                    detail=f"Video quality warning: {inp.quality.blurry_ratio*100:.0f}% blurry frames",
                )
            )
        else:
            checks.append(
                Check(
                    name="Capture quality",
                    status="pass",
                    detail="Lighting and sharpness acceptable",
                )
            )
    else:
        checks.append(
            Check(
                name="Capture quality",
                status="pass",
                detail="Quality metrics not evaluated",
            )
        )

    # 6. Same house
    if not inp.has_anchor:
        checks.append(
            Check(
                name="Same house",
                status="warn",
                detail="First visit on this loan: no anchor visit to compare against",
            )
        )
    elif inp.match and inp.match.anchor_similarity is not None:
        if inp.match.anchor_similarity < policy.same_house_min_similarity:
            checks.append(
                Check(
                    name="Same house",
                    status="fail",
                    detail=(
                        f"Different house: similarity to anchor is {inp.match.anchor_similarity:.2f} "
                        f"(< {policy.same_house_min_similarity:.2f})"
                    ),
                )
            )
        else:
            checks.append(
                Check(
                    name="Same house",
                    status="pass",
                    detail=f"Matches anchor visit (similarity {inp.match.anchor_similarity:.2f})",
                )
            )
    else:
        checks.append(
            Check(
                name="Same house",
                status="warn",
                detail="Anchor visit could not be compared",
            )
        )

    # 7. Fresh footage
    if (
        inp.match
        and inp.match.max_previous_similarity is not None
        and inp.match.max_previous_similarity >= policy.duplicate_min_similarity
    ):
        checks.append(
            Check(
                name="Fresh footage",
                status="fail",
                detail=(
                    f"Reused footage: similarity {inp.match.max_previous_similarity:.3f} matches previous "
                    f"visit {inp.match.previous_visit_id or ''}"
                ),
            )
        )
    else:
        checks.append(
            Check(
                name="Fresh footage",
                status="pass",
                detail="Fresh video footage verified",
            )
        )

    # 8. Gemma pre-check
    if inp.precheck is None or inp.precheck.note == "Gemma pre-check skipped":
        checks.append(
            Check(
                name="Gemma pre-check",
                status="warn",
                detail="Pre-check did not run",
            )
        )
    elif not inp.precheck.building_visible:
        checks.append(
            Check(
                name="Gemma pre-check",
                status="warn",
                detail=f"Pre-check advisory: building not clearly visible ({inp.precheck.note})",
            )
        )
    elif not inp.precheck.real_photo:
        checks.append(
            Check(
                name="Gemma pre-check",
                status="warn",
                detail=f"Pre-check advisory: suspected non-photo or render ({inp.precheck.note})",
            )
        )
    else:
        checks.append(
            Check(
                name="Gemma pre-check",
                status="pass",
                detail="Pre-check passed",
            )
        )

    # 9. Location
    dist = inp.match.distance_m if inp.match else None
    if dist is None:
        if inp.geo_shared:
            checks.append(
                Check(
                    name="Location",
                    status="warn",
                    detail="No plot pin on this loan to compare with",
                )
            )
        else:
            checks.append(
                Check(
                    name="Location",
                    status="warn",
                    detail="The phone did not share its location",
                )
            )
    elif dist > policy.max_distance_m:
        checks.append(
            Check(
                name="Location",
                status="fail",
                detail=f"Far from plot: {dist:.0f} m from plot pin (max {policy.max_distance_m:.0f} m)",
            )
        )
    else:
        checks.append(
            Check(
                name="Location",
                status="pass",
                detail=f"Location verified: {dist:.0f} m from plot pin",
            )
        )

    # 10. Approved plan
    floors = inp.judge.floors_visible
    if inp.plan_floors is not None:
        if floors > inp.plan_floors:
            checks.append(
                Check(
                    name="Approved plan",
                    status="fail",
                    detail=(
                        f"Extra floor beyond plan: visible {floors} floors "
                        f"exceeds approved {inp.plan_floors} floors"
                    ),
                )
            )
        else:
            checks.append(
                Check(
                    name="Approved plan",
                    status="pass",
                    detail=f"Floors visible ({floors}) conforms to approved plan ({inp.plan_floors})",
                )
            )
    else:
        checks.append(
            Check(
                name="Approved plan",
                status="pass",
                detail="No approved plan limitations on file",
            )
        )

    # 11. Stage check
    req_idx = stage_index(inp.required_stage)
    act_idx = stage_index(effective_stage)
    stage_reached = act_idx >= req_idx
    if not stage_reached:
        checks.append(
            Check(
                name="Stage",
                status="fail",
                detail=f"Stage {effective_stage} does not meet required {inp.required_stage}",
            )
        )
    else:
        checks.append(
            Check(
                name="Stage",
                status="pass",
                detail=f"Required stage {inp.required_stage} reached ({effective_stage})",
            )
        )

    # 12. Confidence check
    conf_ok = confidence >= policy.release_confidence
    if not conf_ok:
        checks.append(
            Check(
                name="Confidence",
                status="fail",
                detail=f"Confidence {confidence:.2f} is below required {policy.release_confidence:.2f}",
            )
        )
    else:
        checks.append(
            Check(
                name="Confidence",
                status="pass",
                detail=f"Confidence {confidence:.2f} meets threshold {policy.release_confidence:.2f}",
            )
        )

    # Outcome evaluation
    non_stage_conf_fails = [
        c for c in checks if c.status == "fail" and c.name not in ("Stage", "Confidence")
    ]
    warnings = [c for c in checks if c.status == "warn"]
    stage_check = next(c for c in checks if c.name == "Stage")
    conf_check = next(c for c in checks if c.name == "Confidence")

    if non_stage_conf_fails:
        outcome = "review"
        reasons = [c.detail for c in non_stage_conf_fails]
    elif stage_check.status == "fail" and conf_check.status == "pass":
        outcome = "hold"
        reasons = [stage_check.detail]
        if inp.judge.missing_for_next_stage:
            missing_items = ", ".join(inp.judge.missing_for_next_stage)
            reasons.append(f"Missing: {missing_items}")
    elif not inp.has_anchor or (
        policy.first_visit_needs_engineer
        and (inp.match is None or inp.match.anchor_similarity is None)
    ):
        outcome = "review"
        reasons = ["First visit on this loan: an engineer must review and confirm the baseline anchor"]
    elif stage_check.status == "pass" and conf_check.status == "pass" and not warnings:
        outcome = "release"
        reasons = [f"Stage {effective_stage} verified with {confidence*100:.0f}% confidence"]
    else:
        outcome = "review"
        reasons = []
        if stage_check.status == "fail":
            reasons.append(stage_check.detail)
        if conf_check.status == "fail":
            reasons.append(conf_check.detail)
        for w in warnings:
            reasons.append(w.detail)
        if not reasons:
            reasons.append(f"Requires engineer review (confidence: {confidence:.2f})")

    return Decision(
        outcome=outcome,
        stage=effective_stage,
        confidence=round(confidence, 3),
        reasons=reasons,
        checks=checks,
        decided_by="engine",
    )
