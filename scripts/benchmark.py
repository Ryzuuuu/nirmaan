"""Accuracy and consistency benchmark on stored videos, isolated from the demo data.

    python scripts/benchmark.py RUNS OUT.jsonl [visit_id ...]

Each run copies a stored visit into a fresh loan owned by the lender "benchmark" (never shown on the demo
dashboard), points it at the same stored video, and runs the full production pipeline in process against Vertex AI,
Firestore and Cloud Storage. Webhooks and the BigQuery stream are switched off so analytics stay clean.
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone

os.environ.update({"NIRMAAN_BACKEND": "gcp", "NIRMAAN_TASK_MODE": "inline", "NIRMAAN_WEBHOOK_URL": "",
                   "NIRMAAN_BIGQUERY_TABLE": ""})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.ai import make_ai  # noqa: E402
from app.blobs import make_blob_store  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.pipeline import Services, analyze_visit  # noqa: E402
from app.store import FirestoreRepo  # noqa: E402

RUNS, OUT = int(sys.argv[1]), sys.argv[2]
SOURCES = sys.argv[3:] or [
    "visit_d3651b0ecbc7",  # genuine, university hall, code 611
    "visit_b4edc8f2c584",  # genuine, lived in home, code 781
    "visit_53fe67bd2a20",  # fake, laptop screen
    "visit_49539b4a7d28",  # fake, 2D cartoon
    "visit_68d2055aa9c3",  # fake, replay showing 417 against today's 649
]
LENDER = "benchmark"


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


async def one_run(services: Services, src_id: str, k: int) -> dict:
    repo = services.repo
    src = repo.get_visit(src_id)
    case = repo.get_case(src.case_id)
    now = datetime.now(timezone.utc)
    c = case.model_copy(update={"id": new_id("case"), "lender_id": LENDER, "anchor_visit_id": None,
                                "current_stage": None, "created_at": now,
                                "borrower_name": f"Benchmark {k} of {case.borrower_name}"})
    repo.save_case(c)
    v = src.model_copy(update={
        "id": new_id("visit"), "case_id": c.id, "lender_id": LENDER, "token": secrets.token_urlsafe(24),
        "token_expires_at": now + timedelta(hours=1), "status": "uploaded", "created_at": now, "uploaded_at": now,
        "judge": None, "second_opinion": None, "sceptic": None, "precheck": None, "match": None, "decision": None,
        "evidence": [], "borrower_message": None, "review": None, "dossier": None, "error": None, "timings": {},
        "quality": None})
    repo.save_visit(v)
    t0 = time.time()
    err = None
    try:
        await analyze_visit(services, v.id, c.id)
    except Exception as ex:  # record and carry on
        err = repr(ex)[:300]
    wall = round(time.time() - t0, 1)
    return summarize(repo.get_visit(v.id), src_id, k, src.required_stage, wall, err)


def g(obj, key, default=None):
    if obj is None:
        return default
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def summarize(r, src_id: str, k: int, required: str, wall: float, err) -> dict:
    d = r.decision
    checks = {g(ch, "name"): g(ch, "status") for ch in (g(d, "checks") or [])}
    usage = r.usage
    tokens = (g(usage, "input_tokens", 0) or 0) + (g(usage, "output_tokens", 0) or 0)
    return {"source": src_id, "run": k, "visit": r.id, "required": required, "stage": g(d, "stage"),
            "outcome": g(d, "outcome"), "confidence": g(d, "confidence"), "judge_stage": g(r.judge, "stage"),
            "checks": checks, "decision_ready_s": g(r.timings, "decision_ready_s"), "total_s": g(r.timings, "total_s"),
            "wall_s": wall, "tokens": tokens, "error": err or r.error}


async def main() -> None:
    settings = get_settings()
    services = Services(settings=settings, repo=FirestoreRepo(project=settings.gcp_project),
                        blobs=make_blob_store(settings), ai=make_ai(settings), sink=None)
    sem = asyncio.Semaphore(2)

    async def guarded(src: str, k: int) -> None:
        async with sem:
            res = await one_run(services, src, k)
            with open(OUT, "a", encoding="utf-8") as f:
                f.write(json.dumps(res, default=str) + "\n")
            print(res["source"], res["run"], res["stage"], res["outcome"], res["decision_ready_s"], res["error"], flush=True)

    await asyncio.gather(*(guarded(s, k) for k in range(1, RUNS + 1) for s in SOURCES))


if __name__ == "__main__":
    asyncio.run(main())
