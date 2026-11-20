"""Domain models and the structured outputs requested from Gemini."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

STAGES = ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]
StageCode = Literal["S0", "S1", "S2", "S3", "S4", "S5", "S6"]
Language = Literal["hi", "en", "bn"]
VIEWS = ["front", "sides", "top", "inside_ceiling", "landmark"]


def now() -> datetime:
    return datetime.now(timezone.utc)


def stage_index(code: str | None) -> int:
    return STAGES.index(code) if code in STAGES else -1


# ---------------------------------------------------------------- Gemini structured outputs
class EvidenceItem(BaseModel):
    element: str = Field(description="The construction element seen, for example 'roof slab edge'")
    timestamp: str = Field(description="Where it is visible in the video, as MM:SS")
    note: str = Field(description="One short sentence on what is visible")


class ViewsPresent(BaseModel):
    front: bool
    sides: bool
    top: bool
    inside_ceiling: bool
    landmark: bool


class JudgeResult(BaseModel):
    stage: StageCode
    floors_visible: int
    confidence: float = Field(ge=0, le=1)
    evidence: list[EvidenceItem]
    views_present: ViewsPresent
    challenge_code_read: str | None = Field(default=None, description="The handwritten 3 digit code, or null if not clearly readable")
    advisory_observations: list[str]
    missing_for_next_stage: list[str]


class PreCheck(BaseModel):
    """Gemma's quick look at a few keyframes before the heavier models finish."""
    building_visible: bool
    real_photo: bool
    framing_ok: bool
    note: str = ""
    model: str | None = None


class SceptoSignal(BaseModel):
    timestamp: str
    description: str


class SceptoResult(BaseModel):
    genuine: bool
    signals: list[SceptoSignal]
    code_seen: str | None = None
    confidence: float = Field(ge=0, le=1)


class PlanFacts(BaseModel):
    floors_approved: int = Field(description="Number of floors the approved plan allows, ground floor counts as 1")
    footprint_shape: str = Field(description="Short description of the building footprint, for example 'rectangle, 30 by 40 ft'")
    approx_built_up_sqft: float | None = Field(default=None, description="Approximate built up area per floor in square feet, if stated")
    front_openings: int | None = Field(default=None, description="Doors and windows on the front elevation, if shown")
    rooms: list[str] = Field(description="Rooms named on the ground floor plan")
    notes: str = Field(description="Anything a site inspector should check against, in one or two sentences")


# ---------------------------------------------------------------- decision
class Check(BaseModel):
    name: str
    status: Literal["pass", "warn", "fail"]
    detail: str


class Decision(BaseModel):
    outcome: Literal["release", "hold", "review"]
    stage: StageCode | None = None
    confidence: float | None = None
    reasons: list[str] = []
    checks: list[Check] = []
    decided_by: Literal["engine", "engineer"] = "engine"


class Review(BaseModel):
    reviewer: str
    outcome: Literal["release", "hold"]
    note: str = ""
    set_anchor: bool = False
    at: datetime = Field(default_factory=now)


class Geo(BaseModel):
    lat: float
    lng: float
    accuracy_m: float | None = None


class Evidence(BaseModel):
    element: str
    timestamp: str
    note: str
    frame_key: str | None = None
    annotated_key: str | None = None


class MatchResult(BaseModel):
    anchor_similarity: float | None = None
    max_previous_similarity: float | None = None
    previous_visit_id: str | None = None
    distance_m: float | None = None


class Quality(BaseModel):
    duration_s: float = 0
    frames_sampled: int = 0
    dark_ratio: float = 0
    blurry_ratio: float = 0


# ---------------------------------------------------------------- cases and visits
class CaseCreate(BaseModel):
    borrower_name: str = Field(min_length=1, max_length=120)
    borrower_phone: str | None = Field(default=None, max_length=20)
    loan_ref: str = Field(min_length=1, max_length=60)
    address: str = Field(default="", max_length=300)
    plot_lat: float | None = Field(default=None, ge=-90, le=90)
    plot_lng: float | None = Field(default=None, ge=-180, le=180)
    language: Language = "hi"
    skill_id: str = "lender-default"
    sanctioned_amount: float | None = Field(default=None, ge=0, le=1e9, description="Loan amount in rupees")


class Case(CaseCreate):
    id: str
    lender_id: str
    created_at: datetime = Field(default_factory=now)
    current_stage: StageCode | None = None
    anchor_visit_id: str | None = None
    status: Literal["active", "closed"] = "active"
    plan_key: str | None = None
    plan_mime: str | None = None
    plan_facts: PlanFacts | None = None


VisitStatus = Literal["link_sent", "capturing", "uploaded", "analyzing", "decided", "reviewed", "failed"]


class VisitCreate(BaseModel):
    required_stage: StageCode
    instalment: int | None = Field(default=None, ge=1, le=20)
    note: str = Field(default="", max_length=300)


class Visit(BaseModel):
    id: str
    case_id: str
    lender_id: str
    token: str
    token_expires_at: datetime
    challenge_code: str
    required_stage: StageCode
    instalment: int | None = None
    note: str = ""
    status: VisitStatus = "link_sent"
    created_at: datetime = Field(default_factory=now)
    started_at: datetime | None = None
    uploaded_at: datetime | None = None
    decided_at: datetime | None = None
    video_key: str | None = None
    video_mime: str | None = None
    source_name: str | None = None
    geo: Geo | None = None
    quality: Quality | None = None
    judge: JudgeResult | None = None
    second_opinion: JudgeResult | None = None
    sceptic: SceptoResult | None = None
    precheck: PreCheck | None = None
    match: MatchResult | None = None
    decision: Decision | None = None
    evidence: list[Evidence] = []
    borrower_message: str | None = None
    review: Review | None = None
    usage: dict = {}
    timings: dict = {}
    error: str | None = None


class AuditEvent(BaseModel):
    id: str
    case_id: str
    visit_id: str | None = None
    at: datetime = Field(default_factory=now)
    actor: str
    type: str
    detail: dict = {}


class Lesson(BaseModel):
    """An engineer correction the judge learns from: what the engine said, and what the engineer decided."""
    id: str
    lender_id: str
    visit_id: str
    required_stage: str
    engine_stage: str | None = None
    engine_outcome: str | None = None
    engineer_outcome: str
    note: str = ""
    at: datetime = Field(default_factory=now)
