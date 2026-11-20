# Nirmaan: the exact prompts, in order

Paste each prompt into the Antigravity agent panel (right side, Ctrl+L). **Start a new conversation for every prompt
marked NEW CHAT.** Wait for the agent to finish and pass its "done when" check before the next one.

**Setup already done (20 Nov):** folders, `.env` with a working Gemini key, `.gitignore`, `requirements.txt`,
a `.venv` with every package installed (Python 3.11, google-genai 3.6.1, FastAPI 0.165), `skills/lender-default/`
(the lender rulebook), and `samples/` with a `labels.csv` template. Billing on `nirmaan-prod-541ffe` was **off** at
07:10 IST, so start in **Plan B, local mode** unless the new credits are already linked. Port **8080 is taken by
Apache** on this laptop, so the app uses port **8090**.

---

## Step 0. Already done, except these (5 minutes)

1. Model picker: **Gemini 3.8 Flash, High**.
2. Videos: put at least **one real building video** in `samples/` before Prompt 3, and add its line to
   `samples/labels.csv` (see `samples/README.md`). Prompts 1 and 2 do not need any video.
3. When the cloud credits arrive: link them to project `nirmaan-prod-541ffe` in the Cloud console (Billing), then run
   `gcloud auth application-default login` once, and use the **Plan A switch** prompt at the bottom.

---

## Prompt 1. Kickoff and skeleton (NEW CHAT, High)

```
Read AGENTS.md, BUILD_PLAN.md and the skill list. We are in Plan B (local mode): billing is off on
nirmaan-prod-541ffe, so use NIRMAAN_BACKEND=local and NIRMAAN_USE_VERTEX=false. Port 8080 is used by another program
on this laptop, so the app must run on port 8090 everywhere (uvicorn, docs, scripts).

Build Phase 0 now, using the nirmaan-product and nirmaan-release-rules skills:
1. Already done, do not redo: .venv with every package from requirements.txt installed, the folders app/, web/,
   tests/, deploy/, scripts/, samples/, data/, the .env file, .gitignore, and skills/lender-default/ (SKILL.md and
   stages.yaml). Use .venv/Scripts/python for everything. Never print the .env contents.
2. Only check the folders exist and continue.
3. app/config.py: a pydantic-settings Settings class, prefix NIRMAAN_, reads .env, accepts GEMINI_API_KEY without the
   prefix, with every setting the skills mention (models, fallback chains, backend, use_vertex, vertex_location,
   gcp_project, gcs_bucket, pubsub_topic, task_mode, lender_keys, signing_secret, live_ws_origin, timeouts,
   thresholds). Defaults must suit local mode.
4. skills/lender-default/ already exists: read stages.yaml once so the Settings and loader match it.
5. app/main.py with FastAPI, a /health route and /healthz, and static files mounted at /static from web/.

Run uvicorn on port 8090, call /health, and confirm it returns ok. Do not build anything else yet. Tick Phase 0.
```
**Done when:** the agent shows `/health` returning ok on port 8090.

---

## Prompt 2. Models, storage, decision rule (NEW CHAT, High)

```
Continue with Phase 1 in BUILD_PLAN.md using the nirmaan-product and nirmaan-release-rules skills.

1. app/models.py with every Pydantic model in the product skill: Case, CaseCreate, Visit, VisitCreate, JudgeResult,
   EvidenceItem, ViewsPresent, SceptoResult, SceptoSignal, PlanFacts, PreCheck, Decision, Check, Review, Geo,
   Evidence, MatchResult, Quality, Lesson, AuditEvent, plus STAGES and stage_index.
2. app/store.py: a Repo protocol, a SQLiteRepo storing each record as JSON (tables cases, visits, events, embeddings,
   lessons, thread safe), and a FirestoreRepo with identical methods for later, including match_frames with
   Firestore find_nearest (cosine, filtered by case_id) and score_matches. SQLiteRepo.match_frames does exact
   cosine search in Python and skips vectors of a different length.
3. app/security.py: new_id, capture token, 3 digit challenge code that never starts with 0, require_lender reading
   the keys from the app's settings, HMAC sign and verify for short lived links.
4. app/skills.py: load the lender skill folder into StageDef (with local_names and label(language)) and Policy.
5. app/decision.py: a pure decide() function implementing every check and the outcome rule exactly as the
   release rules skill lists, plus haversine_m, cosine and set_similarity.
6. tests/test_decision.py covering: clean release, hold, low confidence, screen fake, wrong code, missing code,
   reused footage, different house, far from plot, first visit, missing view, extra floor beyond plan, Gemma doubt,
   disagreeing second opinion, same evidence gives same answer.

Run pytest -q until everything passes. Tick Phase 1 with the test count.
```
**Done when:** all decision tests pass.

---

## Prompt 3. Gemini pipeline and model router (NEW CHAT, High)

```
Continue with Phase 2 using the nirmaan-gemini and nirmaan-release-rules skills. Plan B: the main client uses the
Gemini API key with api_version v1beta, not Vertex, but write the Vertex branch too so Plan A only needs a setting.

1. app/ai.py: a GeminiAI class with the model router exactly as the skill describes (zero quota or 404 means skip
   the model for the rest of the process, 503, 504, timeouts and connection errors mean a 120 second cooldown and
   move on, first model gets 2 attempts, last model 3, honour "retry in Ns" capped at 20 s, detect timeouts by
   exception class name, record the model that answered and its tokens). Per request timeout 90 s. Methods:
   upload_video (Files API with the key and polling until ACTIVE; Vertex branch uses a gs:// URI or inline bytes),
   judge (low media resolution, fps 1, JSON schema), sceptic (low resolution video plus 4 full resolution stills),
   embed_images (gemini-embedding-2, 768 dims, at most 4 at once), precheck with Gemma (25 s hard limit, regex JSON),
   annotate with Nano Banana (image model chain, recompress to 1280 px JPEG, local caption fallback when every image
   model is unavailable, which is expected in Plan B), text, read_plan, copilot with automatic function calling,
   release. Also a MockAI with the same methods, used only by the tests.
2. app/frames.py: OpenCV sampling at 1 frame per second that trusts frame timestamps (browser WebM has no duration),
   quality (dark under mean 45, blurry under Laplacian 40), keyframes, nearest, to_jpeg, recompress, parse_ts,
   label_frame, and a local embedding used only by MockAI.
3. app/prompts.py building the guide, judge (with engineer lessons), sceptic, borrower message, plan and Copilot
   prompts from the lender skill, using the wording in the release rules skill.
4. app/pipeline.py: Services dataclass, analyze_visit with upload and frame sampling overlapped, judge, sceptic,
   embeddings and Gemma in parallel, second opinion only between 0.55 and 0.85, matching through repo.match_frames,
   decide(), evidence frames and the borrower message in parallel, everything inside asyncio.timeout(300), audit
   events, timings, usage. apply_review that overrides, sets the anchor, updates the case and saves a Lesson.
5. app/tasks.py: background, inline and pubsub dispatch.
6. scripts/try_video.py: runs the real pipeline on one file from samples/ in a temporary SQLite store and prints
   stage, confidence, decision, checks, models used and seconds.

Run pytest -q, then run scripts/try_video.py on one real video in samples/. Report the result honestly, including
which models actually answered. Tick Phase 2.
```
**While it works:** open AI Studio, paste the judge prompt from `D:\Buildathon\buildathon-kit\3-prompts.md` with one
of your videos, and compare. If a stage is confused, ask the agent to sharpen that stage's text in `stages.yaml`.
**Done when:** one real video prints a sensible stage and decision.

---

## Prompt 4. Borrower capture page and Live voice guide (NEW CHAT, High)

```
Continue with Phase 3 using the nirmaan-ui, nirmaan-product and nirmaan-gemini skills.

1. Copy the reference front end with one terminal command, unchanged:
   cp .agents/skills/nirmaan-ui/web/* web/
   Do not read or retype those files.
2. app/live.py: the WebSocket /api/capture/{token}/live exactly as the nirmaan-gemini skill describes: only visits in
   capturing status, gemini-3.8-live through the API key client with api_version v1beta, the guide speaks first,
   tag byte 1 audio in (PCM 16 kHz) and out (PCM 24 kHz), tag byte 2 JPEG frames, captions, mark_view and
   finish_capture tool calls with tool responses, interruptions, session.receive() reopened after each turn, and a
   scripted mock guide used only when there is no API key.
3. In app/main.py add every borrower route the capture page calls (see the nirmaan-ui skill): GET
   /api/capture/{token} (including stage_name in the borrower's language and live_ws_origin), /start,
   /upload-target, PUT /video for local mode with a size limit, /complete, /status, the WebSocket, /c/{token}
   serving web/capture.html, and a no-cache header on /static so changes show at once. Also a LocalBlobStore with
   HMAC signed view links and a GET /api/blobs/{key} route.
4. Minimal lender routes needed to test: POST /api/cases and POST /api/cases/{id}/visits.

Start the server on port 8090. Create a test loan and visit through the API, open the capture link at
http://localhost:8090/c/<token> in the built in browser, and check the welcome page renders in Hindi. Then tell me
the link so I can test the camera and voice myself in Chrome on this laptop. Tick Phase 3 only after I confirm the
voice spoke and a video got a verdict.
```
**Your test:** open the link in Chrome on the laptop (localhost allows the camera), allow camera and mic, listen for
the Hindi voice and the code, record 30 seconds, send, and wait for the result message.
**Done when:** the voice speaks and a recorded video gets a verdict.

---

## Prompt 5. Lender dashboard (NEW CHAT, High)

```
Continue with Phase 4 using the nirmaan-ui and nirmaan-product skills.

1. Copy the dashboard files unchanged if web/ does not already have them (they came with the capture copy).
2. Build every lender API route the dashboard calls, matching the shapes in the nirmaan-ui skill: /api/me,
   /api/skills/{id}, /api/stats, GET and POST /api/cases, GET /api/cases/{id} returning case, visits, events, ledger,
   risk, plan_url and anchor, /api/cases/{id}/visits with a WhatsApp share text, /api/visits/{id},
   /api/visits/{id}/review, /api/visits/{id}/reanalyze, and /dashboard serving web/dashboard.html. For ledger and
   risk, create app/insights.py now with the ledger and risk functions from the playbook so the loan page works.
   Escape nothing in Python that the page already escapes, but never return raw model HTML.
3. tests/test_flow.py: the full journey through the HTTP API with MockAI and inline tasks: first visit goes to an
   engineer, engineer releases and sets the anchor, a screen fake is caught, a genuine next stage visit is released,
   a re sent old video is caught as reused footage, auth is required, one lender cannot see another's loan.

Run pytest -q until green. Start the server on 8090, sign in at http://localhost:8090/dashboard with
demo-lender-key in the built in browser, create a loan, request a visit, and screenshot the loan page.
Tick Phase 4.
```
**Done when:** you can create a loan, copy a link, record, and see the verdict card on the dashboard.

---

## Prompt 6. Phone test without the cloud (same chat or NEW CHAT, Low)

```
I want to test on my phone. Install cloudflared if it is missing (winget install Cloudflare.cloudflared), run
cloudflared tunnel --url http://localhost:8090 in a separate terminal, and give me the https address and a fresh
capture link that uses it. Make sure capture links and the WebSocket use the tunnel address (set
NIRMAAN_PUBLIC_BASE_URL for this run, live_ws_origin stays empty so the page uses its own origin).
```
**Your test:** open the link on your phone outdoors at a real building, follow the voice, send, read the verdict on the
laptop. Write down the seconds from upload to verdict.

---

## Prompt 7. Day 2 features, one NEW CHAT each (High, stop at lunch)

Paste in this order and test each before the next:

1. ```
   Add Nano Banana evidence annotation through the image model chain and the then and now comparison with the anchor
   visit. In Plan B every image model is unavailable, so confirm the local caption fallback appears on evidence.
   ```
2. ```
   Add the approved plan upload (POST /api/cases/{id}/plan, PDF or image up to 20 MB), Gemini plan reading into
   PlanFacts, the Approved plan check in decide() with a test, and make the dashboard plan card work.
   ```
3. ```
   Complete app/insights.py with analytics per day and add /api/risk and /api/analytics so the Portfolio risk and
   Analytics pages work. Add tests.
   ```
4. ```
   Add the learning loop: every engineer review saves a Lesson, the latest six go into the judge prompt for that
   lender, /api/analytics reports the lesson counts. Add a test that a note appears in the judge prompt.
   ```
5. ```
   Add app/copilot.py with lender scoped tools (portfolio_summary, portfolio_risk, visits_needing_review,
   loan_details) and POST /api/copilot that sends a compact portfolio snapshot in the system prompt and uses
   automatic function calling. Test two questions for real.
   ```
6. ```
   Add the printable audit report (app/report.py, light background forced, POST /api/visits/{id}/report-link with a
   15 minute signed link, GET /report/{id}), HMAC signed webhooks with retries (app/integrations.py), and the
   decision stream (JSON lines locally, BigQuery in cloud mode). Add tests.
   ```

---

## Prompt 8. Measure for the pitch (NEW CHAT, High, Day 2 after lunch)

```
Use the nirmaan-accuracy skill. Build scripts/evaluate.py exactly as the skill describes and run it on samples/
with samples/labels.csv (I have filled in file, true_stage, is_fake, required_stage, code). If wrong releases are
above 0, raise release_confidence in stages.yaml in 0.05 steps and rerun until it is 0. Then write the measured
numbers into D:/Buildathon/buildathon-kit/4-demo-script.md: replace each ★ with the measured value, add a row to the
"Measured facts" table with today's date and the number of videos, and if there are fewer than 5 real videos say
"on our first N real houses". Never fill a number that was not measured. Show me the final table.
```
**Before this prompt:** create `samples/labels.csv` yourself, one row per video, for example
`h01.mp4,S3,no,S3,417`.

---

## Plan A switch (only if new credits or billing are linked)

```
Billing is back on nirmaan-prod-541ffe. Use the nirmaan-gcp-deploy skill. Verify billing with gcloud, then add the
GCSBlobStore with IAM signBlob signing, Pub/Sub dispatch, the /internal/tasks/analyze push endpoint with the query
secret, the Dockerfile, deploy/build_hosting.py and firebase.json, and switch NIRMAAN_USE_VERTEX to true. Store the
Gemini key in Secret Manager from .env without printing it. The project already has the service account, bucket,
topic, push subscription, Firestore indexes and Firebase. Deploy Cloud Run and Firebase Hosting, then run one full
visit on https://nirmaan-prod-541ffe.web.app and report the models that answered and the seconds taken.
```
Before it, run `gcloud auth application-default login` yourself once.

---

## Rescue prompts

- Agent stuck in a loop:
  ```
  Stop. Show me the exact error in one line, read only the relevant part of the skill, and make one targeted fix.
  ```
- Voice guide silent:
  ```
  The voice guide is silent. Check, in order: GEMINI_API_KEY is loaded, the Live client uses api_version v1beta, the
  visit status is capturing, the WebSocket returns 101, and the server log for live errors. Fix the first failure.
  ```
- Something worked before and broke:
  ```
  Run pytest -q and the app. Find what changed since the last ticked phase in BUILD_PLAN.md and fix only that.
  ```
- Quota hit: switch the model picker to Low, start a new chat, and continue with the next prompt.
