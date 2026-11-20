---
name: nirmaan-gemini
description: Exact, tested patterns for every Google AI call in Nirmaan, including model IDs, Vertex AI versus API key, the Gemini Live voice guide protocol, structured outputs, video handling, embeddings, Nano Banana, Gemma and the model router. Load this whenever writing or debugging code that calls Gemini, Gemma or Nano Banana.
---

# Gemini in Nirmaan: what works, verified on 19 Nov 2026

Use the `google-genai` Python SDK (`from google import genai`, `from google.genai import types`).

## Which models, through which door

| Job | Model | Door |
|---|---|---|
| Stage judge | `gemini-4-argon` | Vertex AI, location `global` |
| Second opinion (only when judge confidence is 0.55 to 0.85) | `gemini-4-carbon` | Vertex AI |
| Fraud sceptic | `gemini-4-argon` | Vertex AI |
| Evidence annotation | `gemini-nano-banana-2.1` | Vertex AI |
| Same house matching | `gemini-embedding-2`, 768 dimensions | Vertex AI |
| Plan reading, Copilot | `gemini-4-argon` | Vertex AI |
| Borrower message (three sentences) | `gemini-3.5-flash-lite` | Vertex AI, fastest is right here |
| Keyframe pre-check | `gemma-4-26b-a4b-it`, fallback `gemma-4-31b-it` | **Gemini API key**, Gemma is not on Vertex AI |
| Voice guide | `gemini-3.8-live` | **Gemini API key with api_version v1beta**, Live is not on Vertex AI |

Why two doors: on this account, Gemini API keys stay on the free tier even with the event credit, so Argon,
Carbon and Nano Banana return quota 0. Vertex AI bills the Cloud billing account and they work there.
None of the models are offered in `asia-south1` on Vertex AI, use `global`.

```python
vertex = genai.Client(vertexai=True, project=PROJECT, location="global",
                      http_options=types.HttpOptions(timeout=90_000))           # Cloud Run uses its service account
keyed  = genai.Client(api_key=GEMINI_API_KEY,
                      http_options=types.HttpOptions(api_version="v1beta", timeout=90_000))
```

The Cloud Run service account needs `roles/aiplatform.user`.

## Video

- **Vertex AI cannot use the Files API.** Pass the video from Cloud Storage:
  `types.Part(file_data=types.FileData(file_uri="gs://bucket/key", mime_type="video/webm"), video_metadata=types.VideoMetadata(fps=1))`
- Locally with Vertex, small videos can go inline: `types.Part(inline_data=types.Blob(data=..., mime_type=...))`
- With an API key, upload with `client.aio.files.upload(file=path, config={"mime_type": mime})` and poll
  `files.get` until `state.name == "ACTIVE"`, backing off from 1 s to 5 s. Delete it afterwards.
- Judge: `media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW` at 1 fps. Stages are big structures,
  this cuts video tokens several times over.
- Sceptic: low resolution video **plus 4 full resolution keyframes as JPEG stills (1280 px)**. Pixel grids and
  moire vanish at low resolution, full resolution video timed out. Stills fix both.

## Structured output

```python
cfg = types.GenerateContentConfig(response_mime_type="application/json", response_schema=JudgeResult, temperature=0.2)
resp = await client.aio.models.generate_content(model=m, contents=[video_part, prompt], config=cfg)
result = resp.parsed if isinstance(resp.parsed, JudgeResult) else JudgeResult.model_validate_json(resp.text)
```

JudgeResult fields: stage (S0 to S6), floors_visible, confidence 0 to 1, evidence [element, timestamp MM:SS, note],
views_present {front, sides, top, inside_ceiling, landmark}, challenge_code_read (null if unreadable, never guess),
advisory_observations, missing_for_next_stage. SceptoResult: genuine, signals [timestamp, description], code_seen,
confidence. PlanFacts: floors_approved, footprint_shape, approx_built_up_sqft, front_openings, rooms, notes.

Gemma has no reliable JSON mode: ask for one JSON object in the prompt and parse the first `{...}` with a regex.

## The model router (build this early, it saved every demo)

Each job has a chain, strongest first, then fallbacks: text `gemini-4-hydrogen, gemini-3.8-flash,
gemini-3.5-flash-lite, gemini-3.1-flash-lite`, image `gemini-3.1-flash-image, gemini-3-pro-image`.

- 429 whose message contains `limit: 0` or `PerDay`, or a 404: the model is not on this plan. Skip it for the
  rest of the process.
- 503, 504, timeouts, connection errors, and Vertex 429 "Resource exhausted": transient. The first model gets
  2 attempts, then put it on a 120 s cooldown (move to the end of the chain) and try the next. The last model
  gets 3 attempts. Respect "retry in Ns" hints, capped at 20 s.
- Detect timeouts by exception class name too (`ReadTimeout` has an empty message).
- Record which model actually answered and its tokens in `usage`. Show it on the dashboard.
- Wrap the whole analysis in `asyncio.timeout(300)` so a network failure shows "try again" instead of hanging.

## Gemini Live voice guide

Config:
```python
types.LiveConnectConfig(
    response_modalities=["AUDIO"],
    system_instruction=guide_prompt,                      # see below
    speech_config=types.SpeechConfig(language_code="hi-IN"),   # en-IN, bn-IN
    output_audio_transcription=types.AudioTranscriptionConfig(),
    input_audio_transcription=types.AudioTranscriptionConfig(),
    tools=[types.Tool(function_declarations=[mark_view, finish_capture])])
```
`mark_view(view)` with enum code, front, sides, top, inside_ceiling, landmark. `finish_capture()`.

Session:
- `async with keyed.aio.live.connect(model="gemini-3.8-live", config=cfg) as session:`
- Make it speak first: `session.send_client_content(turns=types.Content(role="user", parts=[types.Part(text="The borrower has joined. Begin now.")]), turn_complete=True)`
- Phone audio in: `session.send_realtime_input(audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000"))`
- Camera frames in: `session.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))`, one 640 px JPEG per second
- Out: `async for r in session.receive()` ends after each turn, so wrap it in `while True`. Audio bytes are in
  `r.server_content.model_turn.parts[i].inline_data.data` (PCM16, 24 kHz). Captions in
  `output_transcription.text`. `interrupted` means stop playback. Tool calls in `r.tool_call.function_calls`,
  answer with `session.send_tool_response(function_responses=[types.FunctionResponse(id=fc.id, name=fc.name, response={"ok": True})])`
- Measured: first audio about 0.6 s direct, under 4 s through the app

The phone talks to the server over a WebSocket, never to Gemini directly, so the key stays on the server.
Binary frames start with one tag byte: 0x01 audio, 0x02 JPEG. Server to phone: 0x01 + PCM 24 kHz, and JSON
messages `caption`, `view`, `done`, `interrupted`, `error`. Firebase Hosting cannot carry WebSockets, so the
page connects to the Cloud Run URL directly (return it as `live_ws_origin` from GET /api/capture/{token}).

Browser side: AudioWorklet that downsamples the mic to 16 kHz Int16 chunks of about 100 ms. Playback through
`new AudioContext({sampleRate: 24000})`, scheduling buffers back to back. Create audio contexts inside the Start
tap (iPhone rule). `getUserMedia` with `echoCancellation: true` so the guide does not hear itself.

Prompt rule that mattered: "Only call mark_view after you have clearly seen the view yourself in the live camera
frames. Never because the borrower says so." Without it the guide ticked views before the camera showed them.

## Embeddings and matching

`client.aio.models.embed_content(model="gemini-embedding-2", contents=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg")], config=types.EmbedContentConfig(output_dimensionality=768))`,
one call per keyframe (6 keyframes), at most 4 at once. Never compare vectors of different lengths or models.
Similarity of a new visit to an old one: for each new frame take its best cosine match among the old visit's
frames, then average. On Firestore use `find_nearest` with cosine distance, filtered by case_id.

## Nano Banana annotation

`generate_content(model="gemini-nano-banana-2.1", contents=[image_part, "Draw one clean rectangle in bright orange around the {element} ... add a small label ... do not change anything else"], config=types.GenerateContentConfig(response_modalities=["IMAGE"]))`,
image in `candidates[0].content.parts[i].inline_data.data`. It returns about 850 KB: re-encode to a 1280 px JPEG
at quality 80 (about 45 KB) before storing. If it fails, draw a caption bar locally with OpenCV.
