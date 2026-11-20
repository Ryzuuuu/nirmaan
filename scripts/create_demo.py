from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings

settings = Settings()
api_key = next(iter(settings.lender_keys.keys()), "demo-lender-key")
base = f"http://localhost:{settings.port}"
headers = {"Content-Type": "application/json", "X-Lender-Key": api_key}

req = urllib.request.Request(
    base + "/api/cases",
    data=json.dumps(
        {
            "borrower_name": "Ramesh Sharma",
            "loan_ref": "HL-DEMO-001",
            "language": "hi",
        }
    ).encode(),
    headers=headers,
    method="POST",
)
case = json.loads(urllib.request.urlopen(req).read())
case_id = case["id"]
print("case_id:", case_id)

req2 = urllib.request.Request(
    base + "/api/cases/" + case_id + "/visits",
    data=json.dumps({"required_stage": "S3"}).encode(),
    headers=headers,
    method="POST",
)
visit = json.loads(urllib.request.urlopen(req2).read())
print("capture_url:", visit["capture_url"])
print("share_text:", visit["share_text"])
