from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any

from app.pipeline import Services, analyze_visit

logger = logging.getLogger("nirmaan.tasks")


async def dispatch_analysis(
    services: Services,
    visit_id: str,
    case_id: str | None = None,
) -> Any:
    """Dispatches video analysis according to NIRMAAN_TASK_MODE (inline, background, or pubsub)."""
    mode = (services.settings.task_mode or "background").lower()

    if mode == "inline":
        logger.info("Executing visit analysis inline for visit=%s", visit_id)
        return await analyze_visit(services, visit_id, case_id)

    elif mode == "pubsub":
        logger.info("Publishing visit analysis to Pub/Sub topic %s", services.settings.pubsub_topic)
        from google.cloud import pubsub_v1

        publisher = pubsub_v1.PublisherClient()
        topic_path = publisher.topic_path(
            services.settings.gcp_project, services.settings.pubsub_topic
        )
        body: dict[str, Any] = {"visit_id": visit_id}
        if case_id:
            body["case_id"] = case_id
        payload = json.dumps(body).encode("utf-8")
        future = publisher.publish(topic_path, payload)
        message_id = await asyncio.to_thread(future.result)
        logger.info("Published PubSub message %s for visit=%s", message_id, visit_id)
        return message_id

    else:
        logger.info("Spawning background asyncio task for visit=%s", visit_id)
        task = asyncio.create_task(analyze_visit(services, visit_id, case_id))

        def _on_done(t: asyncio.Task) -> None:
            if not t.cancelled() and t.exception():
                logger.error("Background analysis failed for visit %s: %s", visit_id, t.exception())

        task.add_done_callback(_on_done)
        return task


async def process_pubsub_message(services: Services, raw_data: bytes | str) -> Any:
    """Processes an incoming Pub/Sub push notification envelope or direct JSON payload."""
    if isinstance(raw_data, str):
        envelope = json.loads(raw_data)
    else:
        envelope = json.loads(raw_data.decode("utf-8"))

    if isinstance(envelope, dict) and "message" in envelope and isinstance(envelope["message"], dict):
        b64_data = envelope["message"].get("data", "")
        decoded = base64.b64decode(b64_data).decode("utf-8")
        data = json.loads(decoded)
    else:
        data = envelope

    visit_id = data["visit_id"]
    case_id = data.get("case_id")

    visit = services.repo.get_visit(visit_id)
    if not visit:
        logger.warning("Pub/Sub message for unknown visit_id=%s; acknowledging.", visit_id)
        return None
    # Pub/Sub delivers at least once. Only analyse a visit that is waiting for analysis, so a redelivered
    # message never runs (and pays for) the same analysis twice.
    if visit.status not in ("uploaded", "analyzing"):
        logger.info("Skipping duplicate delivery for visit=%s in status %s", visit_id, visit.status)
        return visit

    return await analyze_visit(services, visit_id, case_id)
