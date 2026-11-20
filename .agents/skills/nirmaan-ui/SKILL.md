---
name: nirmaan-ui
description: The exact Nirmaan user interface and brand, as reference files to copy unchanged. Load this when creating or changing any page, style, screen, logo or front end behaviour of Nirmaan (borrower capture page, lender dashboard, brand colours, logo).
---

# Nirmaan UI: copy, do not redesign

The folders next to this file hold the finished, tested front end and brand. To save tokens and keep the look
identical, **copy these files into the app unchanged** instead of writing new ones.

| Reference file | Copy to | What it is |
|---|---|---|
| `web/brand.css` | `web/brand.css` | Colour tokens, buttons, chips, inputs, and the `[hidden]` fix |
| `web/capture.html`, `capture.css`, `capture.js` | `web/` | Borrower phone page: welcome, live camera with voice guide, manual upload, upload progress, result |
| `web/pcm-worklet.js` | `web/` | Microphone to 16 kHz PCM for Gemini Live |
| `web/dashboard.html`, `dashboard.css`, `dashboard.js` | `web/` | Lender dashboard: sign in, loans, review queue, risk, analytics, Copilot, loan page, visit cards, review form |
| `brand/Nirmaan_Logo.png`, `brand/Nirmaan_Logo_Mark.png` | project root or `web/` | The logo with wordmark, and the mark alone |
| `brand/build_logo.py` | `scripts/` | Redraws the logo at any size |

## How to use

1. Copy the files with a terminal command (for example `cp -r .agents/skills/nirmaan-ui/web/* web/`). Do not read
   them into the conversation first and do not retype them. That is what saves tokens.
2. The pages expect the API routes and JSON shapes in the nirmaan-product skill. Build the backend to match the
   pages, not the other way round.
3. Pages are served from `/static/` (`app.mount("/static", StaticFiles(directory="web"))`), with
   `/dashboard` returning `web/dashboard.html` and `/c/{token}` returning `web/capture.html`.
4. Only open a reference file when you must change a specific part. Search for the function name first and read
   just those lines.

## What the pages call (so the backend matches)

- Dashboard: `/api/me`, `/api/skills/lender-default`, `/api/stats`, `/api/cases` (GET, POST), `/api/cases/{id}`
  (returns case, visits, events, ledger, risk, plan_url, anchor), `/api/cases/{id}/visits`, `/api/cases/{id}/plan`,
  `/api/visits/{id}/review`, `/api/visits/{id}/reanalyze`, `/api/visits/{id}/report-link`, `/api/risk`,
  `/api/analytics`, `/api/copilot`. Header `X-Lender-Key`.
- Capture page: `/api/capture/{token}` (returns first_name, language, status, required_stage, stage_name, ai,
  borrower_message, live_ws_origin), `/start`, `/upload-target`, `/complete`, `/status`, WebSocket `/live`.

## Brand at a glance

Navy `#0e1a2b`, paper `#f4efe6`, brick `#d4541f`, lighter bricks `#f2ab85` and `#e67e4d`. Font stack Segoe UI,
system UI, Noto Sans Devanagari. The logo is a letter N: two pillars and a diagonal of three bricks in camera
framing corners.

## The data contract (must match exactly)

`contract/models.py` next to this file holds the exact Pydantic models the pages read: field names such as
`Decision.stage`, `Decision.decided_by`, `MatchResult.anchor_similarity`, `distance_m`, `Review.reviewer`,
`Review.outcome`, `Review.note`, `Review.set_anchor`, `Evidence.frame_key`, `Evidence.annotated_key`,
`AuditEvent.type`, `AuditEvent.at`, `Quality.duration_s`, `Visit.started_at`, `uploaded_at`, `decided_at`.
Copy it to `app/models.py` with a terminal command and keep those names. Do not rename fields.

Check names in `Decision.checks` are shown to users as written, so they must be exactly:
"Second opinion", "Genuine capture", "Today's code", "Coverage", "Capture quality", "Same house", "Fresh footage",
"Gemma pre-check", "Location", "Approved plan", "Stage", "Confidence". Status values: "pass", "warn", "fail".
The risk and analytics code also matches on these exact names.

decide() takes a DecisionInputs dataclass: required_stage, judge, second_opinion, sceptic, challenge_code, match,
quality, has_anchor, plan_floors, precheck, geo_shared. Location distance is computed by the pipeline into
MatchResult.distance_m before decide() is called.
