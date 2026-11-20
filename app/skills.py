from __future__ import annotations

from pathlib import Path
from typing import Any
import yaml
from pydantic import BaseModel, Field


class StageDef(BaseModel):
    code: str
    name: str
    local_names: dict[str, str] = Field(default_factory=dict)
    proof: str = ""
    payout_percent: float = 0.0

    def label(self, language: str = "en") -> str:
        """Returns the localized name of the stage if available, else the default name."""
        if language == "en":
            return self.name
        return self.local_names.get(language, self.name)


class Policy(BaseModel):
    release_confidence: float = 0.85
    second_opinion_below: float = 0.85
    second_opinion_above: float = 0.55
    same_house_min_similarity: float = 0.80
    duplicate_min_similarity: float = 0.985
    max_distance_m: float = 150.0
    require_challenge_code: bool = True
    required_views: list[str] = Field(
        default_factory=lambda: ["front", "sides", "top", "inside_ceiling", "landmark"]
    )
    max_dark_ratio: float = 0.5
    max_blurry_ratio: float = 0.6
    first_visit_needs_engineer: bool = True
    stall_days: int = 90
    link_ignored_days: int = 7


class LenderSkill(BaseModel):
    skill_id: str
    stages: list[StageDef]
    policy: Policy = Field(default_factory=Policy)
    judge_notes: str = ""
    guide_notes: str = ""

    @property
    def stage_map(self) -> dict[str, StageDef]:
        return {s.code: s for s in self.stages}

    def get_stage(self, code: str) -> StageDef | None:
        return self.stage_map.get(code)

    def label(self, stage_code: str, language: str = "en") -> str:
        stage = self.get_stage(stage_code)
        return stage.label(language) if stage else stage_code


def load_lender_skill(skill_dir: Path | str, skill_id: str | None = None) -> LenderSkill:
    """Loads a lender skill folder containing stages.yaml."""
    path = Path(skill_dir)
    if not path.is_dir():
        # Try finding as directory relative to current path
        path = Path.cwd() / path

    yaml_file = path / "stages.yaml"
    if not yaml_file.exists():
        raise FileNotFoundError(f"stages.yaml not found at {yaml_file}")

    with open(yaml_file, "r", encoding="utf-8") as f:
        data: dict[str, Any] = yaml.safe_load(f) or {}

    stages_raw = data.get("stages", [])
    stages = [StageDef(**s) for s in stages_raw]
    policy_raw = data.get("policy", {})
    policy = Policy(**policy_raw) if policy_raw else Policy()

    judge_notes = data.get("judge_notes", "").strip()
    guide_notes = data.get("guide_notes", "").strip()

    inferred_id = skill_id or path.name
    return LenderSkill(
        skill_id=inferred_id,
        stages=stages,
        policy=policy,
        judge_notes=judge_notes,
        guide_notes=guide_notes,
    )

