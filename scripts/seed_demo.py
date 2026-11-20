"""Seed a running Nirmaan server with demo loans through its public API.

Usage: python scripts/seed_demo.py http://localhost:8091 demo-lender-key samples/hall_finished.mp4
Only meant for a local server running with NIRMAAN_AI=mock, so it costs no model credits.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

LOANS = [
    {"borrower_name": "Sunita Devi", "loan_ref": "HL-KOL-0042", "address": "Plot 12, Rajarhat, Kolkata",
     "language": "hi", "sanctioned_amount": 2400000, "stage": "S3"},
    {"borrower_name": "Ramesh Sharma", "loan_ref": "HL-KOL-0057", "address": "Ward 9, Barasat",
     "language": "bn", "sanctioned_amount": 1800000, "stage": "S2"},
    {"borrower_name": "Asha Kumari", "loan_ref": "HL-KOL-0063", "address": "Sector 4, Salt Lake",
     "language": "hi", "sanctioned_amount": 3100000, "stage": None},
]


def main(base: str, key: str, video: str) -> None:
    h = {"X-Lender-Key": key}
    with httpx.Client(base_url=base, timeout=120) as c:
        for loan in LOANS:
            stage = loan.pop("stage")
            case = c.post("/api/cases", json=loan, headers=h).raise_for_status().json()
            visit = c.post(f"/api/cases/{case['id']}/visits", json={"required_stage": stage or "S1", "instalment": 2},
                           headers=h).raise_for_status().json()
            if not stage:
                print(case["loan_ref"], "link only", visit["capture_url"])
                continue
            token = visit["capture_url"].rsplit("/", 1)[1]
            c.post(f"/api/capture/{token}/start").raise_for_status()
            target = c.post(f"/api/capture/{token}/upload-target",
                            json={"mime": "video/mp4", "file_name": Path(video).name}).raise_for_status().json()
            c.put(target["url"], content=Path(video).read_bytes(), headers=target["headers"]).raise_for_status()
            t = time.time()
            c.post(f"/api/capture/{token}/complete", json={}).raise_for_status()
            status = c.get(f"/api/capture/{token}/status").json()
            print(case["loan_ref"], status["status"], status["outcome"], f"{time.time() - t:.1f}s")


if __name__ == "__main__":
    main(*sys.argv[1:4])
