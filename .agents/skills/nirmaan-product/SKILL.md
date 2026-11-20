---
name: nirmaan-product
description: The full product specification for Nirmaan, AI site verification for Indian home loans. Load this before building or changing any part of Nirmaan, its data model, API routes, borrower capture page, lender dashboard, or user flows.
---

# Nirmaan product specification

## One line

A lender sends a borrower a link. A Gemini Live voice guides a two minute walkaround of the half built house in
the borrower's language. Gemini decides which construction stage has been reached, checks the video is genuine,
and the lender gets a release, hold or engineer review decision with evidence frames.

## Users

- **Borrower**: a family building its own house with a home loan, often in a small town, more comfortable in Hindi,
  Bengali or Tamil than English. Uses a phone browser. Never installs anything.
- **Lender**: credit and technical teams at affordable housing finance companies, small finance banks, NBFCs.
  Uses the dashboard on a laptop.
- **Engineer**: the lender's technical officer. Reviews only the visits the system was unsure about.

## Stack

- Python 3.12, FastAPI, uvicorn, Pydantic v2, pydantic-settings, OpenCV (opencv-python-headless), numpy, PyYAML
- `google-genai` SDK for every Gemini call
- Plain HTML, CSS and JavaScript for the web pages. No frontend framework, no build step
- Local mode: SQLite file and a local folder. Cloud mode: Firestore, Cloud Storage, Pub/Sub, Cloud Run,
  Firebase Hosting, Secret Manager, BigQuery

## Folder layout

```
app/        config.py models.py store.py blobs.py security.py skills.py prompts.py frames.py
            ai.py decision.py pipeline.py live.py tasks.py insights.py copilot.py report.py integrations.py main.py
web/        brand.css capture.html capture.css capture.js pcm-worklet.js dashboard.html dashboard.css dashboard.js
skills/lender-default/   SKILL.md stages.yaml       (the lender rulebook, see nirmaan-release-rules)
tests/      deploy/      scripts/
```

## Data model (Pydantic)

- **Case** (one loan): id, lender_id, borrower_name, borrower_phone, loan_ref, address, plot_lat, plot_lng,
  language (hi, en, bn), skill_id, sanctioned_amount, current_stage, anchor_visit_id, plan_facts, created_at
- **Visit** (one site visit): id, case_id, lender_id, token (secret link code), token_expires_at (72 h),
  challenge_code (random 3 digits, never starting with 0), required_stage, instalment, status
  (link_sent, capturing, uploaded, analyzing, decided, reviewed, failed), video_key, video_mime, geo,
  quality, judge, second_opinion, sceptic, precheck, match, decision, evidence[], borrower_message,
  review, usage (tokens per model), timings, error
- **AuditEvent**: every step is logged (case_created, link_created, capture_started, video_uploaded,
  analysis_started, decision, engineer_review, webhook_sent)
- **Lesson**: one per engineer review, fed back into the judge prompt (the learning loop)

## API routes

Lender routes need header `X-Lender-Key` (a key mapped to a lender id from settings).

| Method and path | Purpose |
|---|---|
| GET /api/me | Who is signed in, and which AI mode |
| POST /api/cases, GET /api/cases, GET /api/cases/{id} | Loans. Detail returns visits, events, ledger, risk, plan, anchor |
| POST /api/cases/{id}/visits | Create a capture link for a stage. Returns capture_url and a WhatsApp share text |
| POST /api/cases/{id}/plan | Upload the approved building plan (PDF or image). Gemini extracts floors and layout |
| GET /api/visits/{id}, POST /api/visits/{id}/review, POST /api/visits/{id}/reanalyze | Visit detail, engineer decision, retry |
| GET /api/stats, GET /api/risk, GET /api/analytics, POST /api/copilot | Dashboard data and the Copilot chat |
| POST /api/visits/{id}/report-link, GET /report/{id}?exp&sig | Printable audit report behind a 15 minute signed link |

Borrower routes use the token in the URL, no login:

| Method and path | Purpose |
|---|---|
| GET /c/{token} | The capture page |
| GET /api/capture/{token} | First name, language, stage name in the borrower's language, status |
| POST /api/capture/{token}/start | Marks capturing, returns the challenge code |
| WS /api/capture/{token}/live | The Gemini Live voice guide proxy (see nirmaan-gemini) |
| POST /api/capture/{token}/upload-target | Returns where to PUT the video: a signed Cloud Storage URL in cloud mode |
| PUT /api/capture/{token}/video | Local mode upload target only |
| POST /api/capture/{token}/complete | Saves location, marks uploaded, starts analysis |
| GET /api/capture/{token}/status | Polled by the phone until the borrower message is ready |

Also GET /health (Cloud Run blocks /healthz) and POST /internal/tasks/analyze for Pub/Sub push.

## Borrower capture page (mobile first, dark navy)

1. Welcome: "नमस्ते {name}!", the stage in their language, three steps, a consent checkbox, Start button,
   and a "send a recorded video instead" link
2. Live screen: full screen rear camera, recording dot and timer, today's code in a chip, six view chips that
   turn green when the guide confirms them (code, front, sides, top, inside_ceiling, landmark), a caption bubble
   with the guide's words, a live warning when the picture is too dark or shaky, Mute and Send video buttons
3. Upload screen with a progress bar, then a waiting screen that polls status and shows the Hindi result message
4. If the camera fails, fall back to the manual upload screen that shows the code in large digits

## Lender dashboard (light, navy sidebar)

Pages: Loans (stats strip and table), Review queue, Portfolio risk, Analytics (bar chart of decisions per day,
which checks fail most, learning loop count), Copilot (chat over the portfolio).

Loan page: risk chip and flags, stage tracker S0 to S6, disbursement ledger in rupees, approved plan card,
one card per visit with: verdict banner (release green, hold amber, review blue), confidence bar, reasons,
evidence frames annotated by Nano Banana with timestamps, nine checks with pass, warn, fail dots, fraud signals,
then and now comparison with the anchor visit, video player, models that answered, tokens, the borrower message,
an Audit report button, and an engineer review form (name, note, Release, Hold, use as anchor).

## Brand

Navy #0e1a2b, warm paper #f4efe6, brick #d4541f with lighter bricks #f2ab85 and #e67e4d. The logo is a letter N
made of two pillars and a diagonal of three bricks. Make `[hidden] { display: none !important; }` part of the base
CSS, or class display rules will override the hidden attribute and screens will not switch.
