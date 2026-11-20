#!/usr/bin/env python3
"""Run Nirmaan's real AI verification pipeline on video files using a temporary SQLite store.
Supports reading labels from samples/labels.csv and running all samples via --all.
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys
import tempfile
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from app.ai import make_ai
from app.blobs import LocalBlobStore
from app.config import Settings
from app.models import Case, Geo, Visit, now
from app.pipeline import Services, analyze_visit
from app.store import SQLiteRepo


def load_labels(csv_path: Path) -> list[dict[str, str]]:
    """Loads samples/labels.csv into a list of row dicts."""
    if not csv_path.is_file():
        return []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return [row for row in reader if row.get("file")]


def create_synthetic_test_video(output_path: Path, duration_s: int = 10, fps: int = 30) -> None:
    """Generates a 10-second synthetic construction site video with OpenCV."""
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    w, h = 640, 480
    out = cv2.VideoWriter(str(output_path), fourcc, fps, (w, h))

    total_frames = duration_s * fps
    for f in range(total_frames):
        ts_s = f / fps
        img = np.zeros((h, w, 3), dtype=np.uint8)
        img[0:int(h * 0.45)] = (230, 216, 173)  # Sky blue
        img[int(h * 0.45):] = (70, 90, 110)    # Ground brown

        wall_x1, wall_y1 = int(w * 0.2), int(h * 0.35)
        wall_x2, wall_y2 = int(w * 0.8), int(h * 0.8)
        cv2.rectangle(img, (wall_x1, wall_y1), (wall_x2, wall_y2), (40, 60, 180), -1)

        for y in range(wall_y1, wall_y2, 25):
            cv2.line(img, (wall_x1, y), (wall_x2, y), (180, 190, 200), 2)

        win_x1, win_y1 = int(w * 0.4), int(h * 0.45)
        win_x2, win_y2 = int(w * 0.6), int(h * 0.65)
        cv2.rectangle(img, (win_x1, win_y1), (win_x2, win_y2), (230, 216, 173), -1)
        cv2.rectangle(img, (wall_x1, int(h * 0.40)), (wall_x2, int(h * 0.45)), (140, 140, 140), -1)

        paper_x = int(w * 0.25)
        paper_y = int(h * 0.55)
        cv2.rectangle(img, (paper_x, paper_y), (paper_x + 90, paper_y + 55), (250, 250, 250), -1)
        cv2.putText(
            img,
            "542",
            (paper_x + 12, paper_y + 38),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (20, 20, 20),
            2,
            cv2.LINE_AA,
        )

        secs = int(ts_s) % 60
        cv2.putText(
            img,
            f"00:{secs:02d}",
            (20, 35),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2,
        )
        out.write(img)

    out.release()


async def run_single_pipeline(
    video_path: Path,
    row: dict[str, str] | None,
    temp_path: Path,
    index: int = 1,
) -> tuple[dict[str, str], Visit]:
    """Runs Nirmaan analysis pipeline on a single video file."""
    db_file = temp_path / f"nirmaan_try_{index}.db"
    repo = SQLiteRepo(db_file)

    settings = Settings()
    settings.data_dir = temp_path / f"data_{index}"
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    blobs = LocalBlobStore(settings)

    ai = make_ai(settings)
    services = Services(settings=settings, repo=repo, blobs=blobs, ai=ai)

    # Resolve label metadata
    code = (row.get("code") or "542").strip() if row else "542"
    required_stage = (row.get("required_stage") or "S3").strip() if row else "S3"
    true_stage = (row.get("true_stage") or "-").strip() if row else "-"

    case = Case(
        id=f"case_try_{index}",
        lender_id="lender-default",
        borrower_name="Ramesh Sharma",
        loan_ref=f"HL-TRY-{index:03d}",
        address="Plot 42, Sector 12, Jaipur",
        plot_lat=26.9124,
        plot_lng=75.7873,
        language="hi",
    )
    repo.save_case(case)

    video_bytes = video_path.read_bytes()
    mime = "video/mp4" if video_path.suffix.lower() == ".mp4" else "video/webm"
    video_key = f"video_{case.id}{video_path.suffix.lower()}"
    blobs.save(video_key, video_bytes, mime_type=mime)

    visit = Visit(
        id=f"visit_try_{index}",
        case_id=case.id,
        lender_id=case.lender_id,
        token=f"tok_try_{index}",
        token_expires_at=now(),
        challenge_code=code,
        required_stage=required_stage,
        video_key=video_key,
        video_mime=mime,
        geo=Geo(lat=26.91242, lng=75.78731),
    )
    repo.save_visit(visit)

    t_start = time.time()
    try:
        decided_visit = await analyze_visit(services, visit.id, case.id)
    finally:
        repo.close()

    t_elapsed = round(time.time() - t_start, 2)

    d = decided_visit.decision
    j = decided_visit.judge
    s = decided_visit.sceptic

    model_stage = d.stage if d and d.stage else "-"
    conf_str = f"{d.confidence:.2f}" if d and d.confidence is not None else "0.00"
    code_read = str(j.challenge_code_read) if j and j.challenge_code_read else "-"
    genuine_str = "yes" if s and s.genuine else ("no" if s else "-")
    outcome_str = d.outcome if d and d.outcome else "unknown"

    models_seen = sorted(
        set(
            u.get("model")
            for u in (decided_visit.usage or {}).values()
            if isinstance(u, dict) and u.get("model")
        )
    )
    models_str = ", ".join(models_seen) if models_seen else "none"

    result_row = {
        "file": video_path.name,
        "true_stage": true_stage,
        "model_stage": model_stage,
        "confidence": conf_str,
        "code_read": code_read,
        "genuine": genuine_str,
        "outcome": outcome_str,
        "models": models_str,
        "seconds": f"{t_elapsed:.1f}",
    }
    return result_row, decided_visit


def print_table(rows: list[dict[str, str]]) -> None:
    headers = [
        "file",
        "true stage",
        "model stage",
        "confidence",
        "code read",
        "genuine",
        "outcome",
        "models that answered",
        "seconds",
    ]
    keys = [
        "file",
        "true_stage",
        "model_stage",
        "confidence",
        "code_read",
        "genuine",
        "outcome",
        "models",
        "seconds",
    ]

    col_widths = [len(h) for h in headers]
    for r in rows:
        for idx, k in enumerate(keys):
            col_widths[idx] = max(col_widths[idx], len(r.get(k, "")))

    sep_line = "+" + "+".join("-" * (w + 2) for w in col_widths) + "+"
    header_line = "| " + " | ".join(h.ljust(w) for h, w in zip(headers, col_widths)) + " |"

    print("\n" + sep_line)
    print(header_line)
    print(sep_line)
    for r in rows:
        row_line = "| " + " | ".join(r.get(k, "").ljust(w) for k, w in zip(keys, col_widths)) + " |"
        print(row_line)
    print(sep_line + "\n")


async def main() -> None:
    run_all = "--all" in sys.argv
    target_arg = [arg for arg in sys.argv[1:] if arg != "--all"]

    samples_dir = Path("samples")
    labels_path = samples_dir / "labels.csv"
    labels = load_labels(labels_path)
    label_map = {row["file"]: row for row in labels}

    temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    temp_path = Path(temp_dir.name)

    results: list[dict[str, str]] = []

    if run_all:
        if not labels:
            print("[ERROR] --all requested but samples/labels.csv not found or empty.")
            sys.exit(1)

        print(f"[INFO] Running verification pipeline for {len(labels)} sample(s) from labels.csv...")
        for i, row in enumerate(labels, start=1):
            file_name = row["file"]
            video_file = samples_dir / file_name
            if not video_file.is_file():
                print(f"[WARN] Sample video {video_file} not found, skipping.")
                continue

            print(f"\n[{i}/{len(labels)}] Analyzing {file_name} (true_stage={row.get('true_stage')}, code={row.get('code')})...")
            try:
                res, _ = await run_single_pipeline(video_file, row, temp_path, index=i)
                results.append(res)
            except Exception as ex:
                print(f"[ERROR] Failed {file_name}: {ex}")
                results.append({
                    "file": file_name,
                    "true_stage": row.get("true_stage", "-"),
                    "model_stage": "ERROR",
                    "confidence": "0.00",
                    "code_read": "-",
                    "genuine": "-",
                    "outcome": "error",
                    "models": "-",
                    "seconds": "0.0",
                })

        print_table(results)

    else:
        # Single video run
        video_path: Path | None = None
        if target_arg:
            p = Path(target_arg[0])
            if p.is_file():
                video_path = p

        if not video_path and samples_dir.is_dir():
            candidates = list(samples_dir.glob("*.webm")) + list(samples_dir.glob("*.mp4"))
            if candidates:
                video_path = candidates[0]

        is_synthetic = False
        if not video_path:
            is_synthetic = True
            video_path = temp_path / "synthetic_test.mp4"
            print(f"[INFO] Generating synthetic test video at {video_path}...")
            create_synthetic_test_video(video_path, duration_s=10)

        row = label_map.get(video_path.name)
        print(f"[INFO] Analyzing single video: {video_path.name} (label row found: {row is not None})")
        res, decided_visit = await run_single_pipeline(video_path, row, temp_path, index=1)
        results.append(res)
        print_table(results)

        d = decided_visit.decision
        print(f"Outcome: {d.outcome.upper() if d else 'UNKNOWN'}")
        print(f"Stage:   {d.stage if d else 'UNKNOWN'}")
        if d and d.checks:
            for c in d.checks:
                mark = "PASS" if c.status == "pass" else ("WARN" if c.status == "warn" else "FAIL")
                print(f"  [{mark:4s}] {c.name:18s} - {c.detail}")


if __name__ == "__main__":
    asyncio.run(main())
