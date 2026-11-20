from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NIRMAAN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API Keys & Auth
    gemini_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("GEMINI_API_KEY", "NIRMAAN_GEMINI_API_KEY"),
    )
    lender_keys: Any = Field(
        default_factory=lambda: {
            "test-lender-key": "lender-default",
            "demo-lender-key": "demo",
        }
    )
    signing_secret: str = "dev-secret-change-in-prod"
    task_secret: str = "dev-task-secret"

    # Backend & Infrastructure
    env: str = "dev"
    ai: str = "auto"  # "auto" picks Gemini when a key or Vertex is set, "mock" forces the offline MockAI
    backend: str = "local"  # "local" or "gcp"
    use_vertex: bool = False
    vertex_location: str = "global"
    gcp_project: str = Field(
        default="nirmaan-prod-541ffe",
        validation_alias=AliasChoices("NIRMAAN_GCP_PROJECT", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT"),
    )
    gcs_bucket: str = "nirmaan-prod-541ffe-nirmaan-videos"
    pubsub_topic: str = "nirmaan-analyze"
    task_mode: str = "background"  # "inline", "background", or "pubsub"
    port: int = Field(
        default=8090,
        validation_alias=AliasChoices("NIRMAAN_PORT", "PORT"),
    )

    # Networking & Base URLs
    public_base_url: str = "http://localhost:8090"
    live_ws_origin: str = ""

    # Integrations
    webhook_url: str = ""  # the lender's loan system receives every decision here, signed with HMAC SHA256
    webhook_secret: str = "dev-webhook-secret"
    live_record_audio: bool = False  # local demo recordings only: keep the guide voice as a WAV
    bigquery_table: str = ""  # project.dataset.table for the decision stream in cloud mode

    # Timeouts & Limits
    request_timeout: float = 90.0
    analysis_timeout: float = 300.0
    cooldown: float = 60.0
    precheck_timeout: float = 25.0
    lessons_in_prompt: int = 5

    # Storage paths
    data_dir: Path = Path("data")
    skills_dir: Path = Path("skills")

    # AI Models & Chains
    model_judge: str = "gemini-3.8-flash"
    model_judge_chain: list[str] = [
        "gemini-3.8-flash",
        "gemini-4-argon",
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]
    model_second_opinion: str = "gemma-4-31b-it"
    model_second_opinion_chain: list[str] = [
        "gemma-4-31b-it",
        "gemma-4-26b-a4b-it",
    ]
    model_sceptic: str = "gemini-3.8-flash"
    model_sceptic_chain: list[str] = [
        "gemini-3.8-flash",
        "gemini-4-argon",
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
    ]
    model_nano_banana: str = "gemini-nano-banana-2.1"
    model_image_chain: list[str] = [
        "gemini-nano-banana-2.1",
        "gemini-3.1-flash-image",
        "gemini-3-pro-image",
    ]
    model_embedding: str = "gemini-embedding-2"
    model_embedding_dims: int = 768
    model_text_chain: list[str] = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.1-flash-lite",
    ]
    model_copilot_chain: list[str] = [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-4-hydrogen",
    ]
    model_borrower_message: str = "gemini-3.5-flash-lite"
    model_precheck: str = "gemma-4-26b-a4b-it"
    model_precheck_fallback: str = "gemma-4-31b-it"
    model_live: str = "gemini-3.8-live"

    @field_validator("lender_keys", mode="after")
    @classmethod
    def parse_lender_keys(cls, v: Any) -> dict[str, str]:
        if isinstance(v, dict):
            return {str(k): str(val) for k, val in v.items()}
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return {}
            if v.startswith("{"):
                try:
                    loaded = json.loads(v)
                    if isinstance(loaded, dict):
                        return {str(k): str(val) for k, val in loaded.items()}
                except Exception:
                    pass
            out: dict[str, str] = {}
            for item in v.split(","):
                if ":" in item:
                    lender_id, key = item.split(":", 1)
                    out[key.strip()] = lender_id.strip()
            return out
        return {}


@lru_cache
def get_settings() -> Settings:
    return Settings()
