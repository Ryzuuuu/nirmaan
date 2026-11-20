# Nirmaan build plan

Agents: work top to bottom. Tick a box only after it runs. Add a one line note of what was verified.
Exact prompts in order: `PROMPTS.md` in this folder. Background: `D:/Buildathon/buildathon-kit/5-rebuild-playbook.md`.
This laptop: port 8080 is taken by Apache, so the app runs on port 8090.

## How we are scored (City Buildathon slide, 20 Nov)

| Parameter | Weight | What it means for the build |
|---|---|---|
| Functional Product and Implementation | 30% | The end to end flow must work live: link, voice guide, upload, verdict, dashboard. Never trade this for an extra feature |
| Technical Architecture and Engineering Quality | 20% | Clean modules, tests passing, the router, plain code decision rule, cloud services used properly |
| Google AI Integration and Implementation Depth | 20% | Gemini Live, Gemini 4 judge and sceptic, Embedding 2, Gemma, Nano Banana, Vertex AI, each with a real job |
| Problem and Solution Alignment | 15% | Every feature must serve lenders verifying construction stages and borrowers getting paid faster |
| UX, Usability and Accessibility | 10% | Hindi first, big text, captions for the voice, works one handed on a cheap phone, clear errors, keyboard and screen reader friendly |
| Innovation and Differentiation | 5% | Challenge code on paper, voice guided capture, learning loop |

## Setup (done 20 Nov, before the event)
- [x] Folders, `.env` with a working Gemini key, `.gitignore`, `requirements.txt`, `.venv` with all packages,
      `skills/lender-default/`, `samples/labels.csv` template. Do not redo these.

## First, which mode? (billing was off on 20 Nov after the event credit ended)

Run `gcloud billing projects describe nirmaan-prod-541ffe --format="value(billingEnabled)"`.
- **True (new credits or billing added)**: Plan A. Cloud mode exactly as below, models on Vertex AI.
- **False**: Plan B. Build and demo in local mode with no cloud cost:
  `NIRMAAN_BACKEND=local`, `NIRMAAN_USE_VERTEX=false`, SQLite and local files, models through the free Gemini API key
  in `.env` (gemini-4-hydrogen, gemini-3.8-flash, gemini-3.5-flash-lite, gemini-3.8-live for voice, gemini-embedding-2,
  Gemma). Argon, Carbon and Nano Banana are not on the free tier, so the router falls back and evidence gets a local
  caption. For the phone test, expose the laptop over https with a tunnel (`cloudflared tunnel --url http://localhost:8080`).
  Skip Phase 5 until billing returns. Every feature still works.

## Day 1
- [x] **Phase 0 Skeleton**: FastAPI app, folders, settings, `/health`, venv, `skills/lender-default` (skills: nirmaan-product, nirmaan-release-rules). Verified: `/health` returns status ok on port 8090.
- [x] **Phase 1 Models, storage, decision rule** with tests (nirmaan-product, nirmaan-release-rules). Verified: 20 passed tests in pytest matching UI data contract, exact check names, and store operations.
- [x] **Phase 2 Gemini pipeline and model router** (nirmaan-gemini). Verified: samples/hall_finished.mp4 evaluated to Stage S6, confidence 0.65, code 417 read, decision REVIEW via gemini-4-hydrogen, gemini-3.5-flash-lite, and gemini-embedding-2.
- [ ] **Phase 3 Capture page and Live voice guide** (nirmaan-ui: copy the capture files unchanged, then nirmaan-gemini for app/live.py). Done when on localhost the guide speaks, reads the code, ticks views, and a video gets a verdict.
- [ ] **Phase 4 Lender dashboard** (nirmaan-ui: copy the dashboard files unchanged, then build the matching API routes). Done when a loan, link, recording and verdict all show.
- [x] **Phase 5 Deploy** to project nirmaan-prod-541ffe (nirmaan-gcp-deploy). Verified: Cloud Run revision `nirmaan-00010-vzz` in `asia-south1`, Firebase Hosting `https://nirmaan-prod-541ffe.web.app`, Firestore indexes, GCS V4 IAM signBlob upload, and Pub/Sub push analysis verified live (`S6`, confidence `0.95`, `gemini-4-argon` + `gemini-nano-banana-2.1` + `gemini-embedding-2`, `253.11 s`).

## Day 2 (stop adding features at lunch)
- [x] **Accessibility and UX pass** (10% of the score): capture page text at least 18 px, contrast checked, aria labels on every button, captions always visible for the voice, clear Hindi error messages, focus order on the dashboard, works with one hand on a small phone
- [ ] Nano Banana evidence boxes and then and now comparison
- [x] Approved plan upload and plan check
- [ ] Ledger, risk and analytics pages
- [ ] Learning loop from engineer reviews
- [x] Copilot with function calling
- [ ] Audit report, webhooks, BigQuery stream
- [ ] **Phase 8 Measure** (nirmaan-accuracy): build scripts/evaluate.py, run it on `samples/` with labels.csv, calibrate the threshold until wrong releases are 0, write the measured numbers into D:/Buildathon/buildathon-kit/4-demo-script.md
- [ ] Final deploy

## Not code, but scored (do these yourself)
- [ ] Call one housing finance or bank branch near you (5 minutes): ask how they check construction stages and what a
      site visit costs them. Write the answer in the pitch Q&A. Strengthens Problem and solution fit (15%).
- [ ] Record the backup video of the full phone flow once Phase 4 works.

## Notes and assumptions
