"""Domain models and the structured outputs requested from Gemini."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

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


class SecondOpinionResult(JudgeResult):
    """Independent Gemma second opinion: lists visible evidence with timestamps first, then stage."""
    evidence: list[EvidenceItem] = []
    views_present: ViewsPresent = Field(
        default_factory=lambda: ViewsPresent(
            front=True, sides=True, top=True, inside_ceiling=True, landmark=True
        )
    )
    floors_visible: int = 1
    stage: StageCode = "S0"
    confidence: float = Field(default=0.5, ge=0, le=1)
    challenge_code_read: str | None = None
    advisory_observations: list[str] = []
    missing_for_next_stage: list[str] = []


class BorrowerMessage(BaseModel):
    """Three kind sentences in the borrower's language."""
    text: str
    language: Language = "hi"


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
    dossier: VisitDossier | None = None
    error: str | None = None


class StepRecord(BaseModel):
    step: str
    model: str
    ok: bool
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    output: Any = None


class VisitDossier(BaseModel):
    visit_id: str = ""
    case_id: str = ""
    required_stage: StageCode = "S0"
    challenge_code: str = ""
    has_anchor: bool = False
    plan_floors: int | None = None
    geo_shared: bool = False
    steps: list[StepRecord] = []

    def record(
        self,
        step: str,
        model: str,
        ok: bool,
        seconds: float,
        usage: dict | None = None,
        output: Any = None,
    ) -> StepRecord:
        u = usage or {}
        in_tok = int(u.get("input_tokens", 0) or 0)
        out_tok = int(u.get("output_tokens", 0) or 0)
        rec = StepRecord(
            step=step,
            model=model or str(u.get("model") or "unknown"),
            ok=ok,
            seconds=round(float(seconds), 2),
            input_tokens=in_tok,
            output_tokens=out_tok,
            output=output,
        )
        self.steps = [s for s in self.steps if s.step != step] + [rec]
        return rec

    def get_step(self, step: str) -> StepRecord | None:
        for s in self.steps:
            if s.step == step:
                return s
        return None

    def get_output(self, step: str, model_cls: type[BaseModel] | None = None) -> Any:
        rec = self.get_step(step)
        if not rec or not rec.ok or rec.output is None:
            return None
        if model_cls is not None:
            if isinstance(rec.output, model_cls):
                return rec.output
            if isinstance(rec.output, dict):
                return model_cls.model_validate(rec.output)
        return rec.output


Visit.model_rebuild()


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
