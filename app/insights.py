"""Disbursement ledger, loan risk scoring, and portfolio analytics."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Sequence

from app.models import Case, Lesson, Visit, stage_index
from app.skills import LenderSkill

CHECK_NAMES = [
    "Second opinion",
    "Genuine capture",
    "Today's code",
    "Coverage",
    "Capture quality",
    "Same house",
    "Fresh footage",
    "Gemma pre-check",
    "Location",
    "Approved plan",
    "Stage",
    "Confidence",
]


def effective_outcome(visit: Visit) -> str | None:
    if visit.review:
        return visit.review.outcome
    if visit.decision:
        return visit.decision.outcome
    return None


def ledger(case: Case, visits: Sequence[Visit], skill: LenderSkill) -> dict[str, Any]:
    """Builds the stage disbursement ledger for a loan case."""
    released_indices = [stage_index(case.current_stage)]
    for v in visits:
        if effective_outcome(v) == "release":
            released_indices.append(stage_index(v.required_stage))
            if v.decision and v.decision.stage:
                released_indices.append(stage_index(v.decision.stage))
    max_released_idx = max(released_indices) if released_indices else -1

    requested_stages = {v.required_stage for v in visits}
    sanctioned = case.sanctioned_amount

    rows: list[dict[str, Any]] = []
    for s in skill.stages:
        if s.payout_percent <= 0:
            continue
        idx = stage_index(s.code)
        if max_released_idx >= idx:
            status = "released"
        elif s.code in requested_stages:
            status = "pending"
        else:
            status = "future"

        pct = int(s.payout_percent) if float(s.payout_percent).is_integer() else s.payout_percent
        amount = round(sanctioned * (s.payout_percent / 100.0), 2) if sanctioned is not None else None
        rows.append(
            {
                "stage": s.code,
                "name": s.name,
                "percent": pct,
                "amount": amount,
                "status": status,
            }
        )

    released_pct = sum(r["percent"] for r in rows if r["status"] == "released")
    released_amount = round(sanctioned * (released_pct / 100.0), 2) if sanctioned is not None else None

    return {
        "sanctioned": sanctioned,
        "released_pct": released_pct,
        "released_amount": released_amount,
        "rows": rows,
    }


def risk(case: Case, visits: Sequence[Visit], skill: LenderSkill) -> dict[str, Any]:
    """Computes explainable risk score, level, and human-readable signal flags for a loan."""
    score = 0
    flags: list[str] = []

    def _add(points: int, flag: str) -> None:
        nonlocal score
        if flag not in flags:
            flags.append(flag)
            score += points

    now_dt = datetime.now(timezone.utc)

    for v in visits:
        if v.sceptic and not v.sceptic.genuine:
            _add(45, "Fake or screen capture detected")

        if v.decision and v.decision.checks:
            for chk in v.decision.checks:
                if chk.status != "fail":
                    continue
                if chk.name == "Genuine capture":
                    _add(45, "Fake or screen capture detected")
                elif chk.name == "Fresh footage":
                    _add(40, "Reused footage from an earlier visit")
                elif chk.name == "Same house":
                    _add(40, "Building does not match the anchor visit")
                elif chk.name == "Approved plan":
                    _add(30, "More floors visible than approved plan allows")
                elif chk.name == "Location":
                    _add(25, "Capture location far from plot pin")
                elif chk.name == "Today's code":
                    _add(20, "Challenge code missing or wrong")

        if effective_outcome(v) == "hold":
            _add(15, f"Visit for {v.required_stage} is on hold")

        if v.status == "link_sent" and v.created_at:
            age_days = (now_dt - v.created_at).total_seconds() / 86400.0
            if age_days >= skill.policy.link_ignored_days:
                _add(15, f"Capture link ignored for {int(age_days)} days")

    if visits:
        latest_dt = max((v.created_at for v in visits if v.created_at), default=None)
        if latest_dt:
            idle_days = (now_dt - latest_dt).total_seconds() / 86400.0
            if idle_days >= skill.policy.stall_days and case.current_stage != "S6":
                _add(20, f"No site progress for {int(idle_days)} days")

    score = min(100, score)
    if score >= 50:
        level = "high"
    elif score >= 20:
        level = "medium"
    else:
        level = "low"

    lg = ledger(case, visits, skill)

    return {
        "case_id": case.id,
        "borrower": case.borrower_name,
        "loan_ref": case.loan_ref,
        "score": score,
        "level": level,
        "flags": flags,
        "current_stage": case.current_stage,
        "released_pct": lg["released_pct"],
        "sanctioned": case.sanctioned_amount,
        "released_amount": lg["released_amount"],
    }


def analytics(
    cases: Sequence[Case],
    visits: Sequence[Visit],
    lessons: Sequence[Lesson],
    skill: LenderSkill,
    lessons_in_prompt: int = 5,
    days: int = 30,
) -> dict[str, Any]:
    """Computes portfolio analytics summary."""
    decided_visits = [v for v in visits if v.status in ("decided", "reviewed") and v.decision]
    decided_count = len(decided_visits)

    auto_decided = [
        v for v in decided_visits if v.decision and v.decision.outcome in ("release", "hold") and v.decision.decided_by == "engine"
    ]
    auto_rate = (len(auto_decided) / decided_count) if decided_count else None

    fraud_caught = 0
    durations: list[float] = []
    total_tokens = 0
    token_visits = 0

    checks_tally: dict[str, dict[str, int]] = {
        name: {"pass": 0, "warn": 0, "fail": 0} for name in CHECK_NAMES
    }

    for v in decided_visits:
        is_fake = bool(v.sceptic and not v.sceptic.genuine)
        if v.decision and v.decision.checks:
            for c in v.decision.checks:
                if c.name not in checks_tally:
                    checks_tally[c.name] = {"pass": 0, "warn": 0, "fail": 0}
                if c.status in ("pass", "warn", "fail"):
                    checks_tally[c.name][c.status] += 1
                if c.name in ("Genuine capture", "Fresh footage", "Same house") and c.status == "fail":
                    is_fake = True
        if is_fake:
            fraud_caught += 1

        t_s = (v.timings or {}).get("total_s") or (v.timings or {}).get("total")
        if isinstance(t_s, (int, float)) and t_s > 0:
            durations.append(float(t_s))

        if isinstance(v.usage, dict):
            v_tok = 0
            for u in v.usage.values():
                if isinstance(u, dict) and u.get("model"):
                    v_tok += int(
                        u.get("total_tokens")
                        or (u.get("input_tokens", 0) + u.get("output_tokens", 0))
                        or u.get("tokens", 0)
                    )
            if v_tok > 0:
                total_tokens += v_tok
                token_visits += 1

    visits_by_case: dict[str, list[Visit]] = {}
    for v in visits:
        visits_by_case.setdefault(v.case_id, []).append(v)

    risk_levels = {"low": 0, "medium": 0, "high": 0}
    for c in cases:
        r = risk(c, visits_by_case.get(c.id, []), skill)
        risk_levels[r["level"]] = risk_levels.get(r["level"], 0) + 1

    # Decisions per day for the chart, oldest first, using the outcome that stands after any engineer review.
    today = datetime.now(timezone.utc).date()
    per_day = {
        (today - timedelta(days=i)).isoformat(): {"release": 0, "hold": 0, "review": 0} for i in range(days - 1, -1, -1)
    }
    for v in decided_visits:
        when = v.decided_at or v.created_at
        out = effective_outcome(v)
        if when and out in ("release", "hold", "review"):
            key = when.date().isoformat()
            if key in per_day:
                per_day[key][out] += 1
    sanctioned = sum(c.sanctioned_amount or 0 for c in cases)
    released = sum(ledger(c, visits_by_case.get(c.id, []), skill)["released_amount"] or 0 for c in cases)

    disagreements = sum(
        1 for l in lessons if l.engine_outcome and l.engine_outcome != l.engineer_outcome
    )

    return {
        "decided": decided_count,
        "auto_rate": auto_rate,
        "fraud_caught": fraud_caught,
        "median_decision_s": round(median(durations), 1) if durations else None,
        "checks": checks_tally,
        "risk_levels": risk_levels,
        "tokens_per_check": round(total_tokens / token_visits) if token_visits else None,
        "days": [{"date": d, **counts} for d, counts in per_day.items()],
        "sanctioned": sanctioned,
        "released": released,
        "lessons": {
            "total": len(lessons),
            "disagreements": disagreements,
            "in_prompt": min(len(lessons), lessons_in_prompt),
        },
    }
