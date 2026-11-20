#!/usr/bin/env python3
"""Builds hosting/static/ from web/ and writes firebase.json."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Firebase Hosting bundle and firebase.json")
    parser.add_argument("--service", default="nirmaan", help="Cloud Run service ID")
    parser.add_argument("--region", default="asia-south1", help="Cloud Run region")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    web_dir = root / "web"
    hosting_dir = root / "hosting"
    static_dir = hosting_dir / "static"

    if hosting_dir.exists():
        shutil.rmtree(hosting_dir)
    static_dir.mkdir(parents=True, exist_ok=True)

    for item in web_dir.iterdir():
        if item.is_file():
            shutil.copy2(item, static_dir / item.name)

    firebase_cfg = {
        "firestore": {
            "indexes": "firestore.indexes.json",
        },
        "hosting": {
            "public": "hosting",
            "ignore": ["firebase.json", "**/.*", "**/node_modules/**"],
            "headers": [
                {
                    "source": "/static/**",
                    "headers": [{"key": "Cache-Control", "value": "no-cache"}],
                },
                {
                    "source": "**",
                    "headers": [
                        {"key": "Content-Security-Policy", "value": "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; img-src 'self' data: blob: https:; media-src 'self' blob: https:; connect-src 'self' https: wss:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; worker-src 'self' blob:"},
                        {"key": "X-Frame-Options", "value": "DENY"},
                        {"key": "X-Content-Type-Options", "value": "nosniff"},
                        {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                        {"key": "Permissions-Policy", "value": "camera=(self), microphone=(self), geolocation=(self)"},
                    ],
                },
            ],
            "rewrites": [
                {"source": "/api/**", "run": {"serviceId": args.service, "region": args.region}},
                {"source": "/report/**", "run": {"serviceId": args.service, "region": args.region}},
                {"source": "/internal/**", "run": {"serviceId": args.service, "region": args.region}},
                {"source": "/health", "run": {"serviceId": args.service, "region": args.region}},
                {"source": "/c/**", "destination": "/static/capture.html"},
                {"source": "/dashboard", "destination": "/static/dashboard.html"},
                {"source": "/", "destination": "/static/dashboard.html"},
            ],
        },
    }

    firebase_json_path = root / "firebase.json"
    firebase_json_path.write_text(json.dumps(firebase_cfg, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared {static_dir} and wrote {firebase_json_path}")


if __name__ == "__main__":
    main()
