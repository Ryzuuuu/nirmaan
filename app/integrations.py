"""Outbound integrations: a signed webhook to the lender's loan system, and a decision stream for analytics.

Webhook bodies are signed with HMAC SHA256 in the X-Nirmaan-Signature header, so the receiver can prove the call
came from Nirmaan. Every decision also streams to BigQuery in cloud mode (or a JSON lines file locally), so a
lender can build portfolio dashboards in Looker Studio without touching our database.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path
from typing import Any

from app.config import Settings
from app.models import AuditEvent, Case, Visit, now
from app.security import new_id

log = logging.getLogger("nirmaan.integrations")


def sign_payload(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_payload(secret: str, body: bytes, signature: str) -> bool:
    return hmac.compare_digest(sign_payload(secret, body), signature or "")


def decision_payload(event: str, case: Case, visit: Visit) -> dict[str, Any]:
    d = visit.decision
    return {
        "event": event,
        "sent_at": now().isoformat(),
        "lender_id": visit.lender_id,
        "loan_ref": case.loan_ref,
        "case_id": case.id,
        "visit_id": visit.id,
        "instalment": visit.instalment,
        "required_stage": visit.required_stage,
        "outcome": d.outcome if d else None,
        "stage_seen": d.stage if d else None,
        "confidence": d.confidence if d else None,
        "decided_by": d.decided_by if d else None,
        "seconds_to_decision": (visit.timings or {}).get("decision_ready_s"),
        "reasons": d.reasons if d else [],
        "checks": [c.model_dump() for c in d.checks] if d else [],
    }


async def send_webhook(settings: Settings, payload: dict) -> tuple[bool, str]:
    if not settings.webhook_url:
        return False, "not configured"
    import httpx

    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Nirmaan-Signature": sign_payload(settings.webhook_secret, body),
        "X-Nirmaan-Event": payload["event"],
    }
    last = ""
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.post(settings.webhook_url, content=body, headers=headers)
            if r.status_code < 300:
                return True, f"HTTP {r.status_code}"
            last = f"HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break  # the receiver rejected it, retrying will not help
        except Exception as e:
            last = str(e)[:120]
        await asyncio.sleep(2 ** attempt)
    log.warning("webhook failed: %s", last)
    return False, last


class DecisionSink:
    """Appends one analytics row per decision. Analytics must never break a decision, so errors are only logged."""

    def __init__(self, settings: Settings):
        self.s = settings
        self._bq = None
        if settings.backend == "gcp" and settings.bigquery_table:
            from google.cloud import bigquery

            self._bq = bigquery.Client(project=settings.gcp_project)

    @property
    def target(self) -> str:
        return "bigquery" if self._bq is not None else "jsonl"

    def write(self, payload: dict) -> None:
        row = {**payload, "reasons": json.dumps(payload["reasons"]), "checks": json.dumps(payload["checks"])}
        try:
            if self._bq is not None:
                errors = self._bq.insert_rows_json(self.s.bigquery_table, [row])
                if errors:
                    log.warning("bigquery insert errors: %s", errors)
            else:
                path: Path = Path(self.s.data_dir) / "exports" / "decisions.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as e:
            log.warning("decision sink failed: %s", e)


async def publish_decision(services: Any, event: str, case: Case, visit: Visit) -> None:
    """Streams the decision to analytics and notifies the lender's loan system, recording both in the audit trail."""
    payload = decision_payload(event, case, visit)
    if services.sink is not None:
        await asyncio.to_thread(services.sink.write, payload)
    if services.settings.webhook_url:
        ok, detail = await send_webhook(services.settings, payload)
        services.repo.save_event(
            AuditEvent(
                id=new_id("ev"),
                case_id=case.id,
                visit_id=visit.id,
                actor="nirmaan",
                type="webhook_sent" if ok else "webhook_failed",
                detail={"event": event, "result": detail},
            )
        )
