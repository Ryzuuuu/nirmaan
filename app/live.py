"""WebSocket /api/capture/{token}/live — Gemini Live voice guide proxy.

Binary frames from phone:
  byte 0 == 0x01 → PCM 16 kHz audio payload
  byte 0 == 0x02 → JPEG frame payload
Text frames: JSON {"type":"stop"}

Binary frames to phone:
  byte 0 == 0x01 + PCM 24 kHz audio

JSON messages to phone:
  {"type":"caption","text":"..."}
  {"type":"view","code":"front"}
  {"type":"done"}
  {"type":"interrupted"}
  {"type":"error","detail":"..."}
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.models import Visit
from app.prompts import guide_prompt

logger = logging.getLogger("nirmaan.live")


# ── Mock guide (no API key) ──────────────────────────────────────────────────

class MockGuideSession:
    """Deterministic scripted guide for testing without a Gemini API key."""

    SCRIPT = [
        ("audio", b"\x00" * 320),  # silence placeholder
        ("caption", "नमस्ते! मैं निर्माण हूँ। आइए शुरू करते हैं।"),
        ("view", "front"),
        ("view", "sides"),
        ("view", "top"),
        ("view", "inside_ceiling"),
        ("view", "landmark"),
        ("done", None),
    ]

    def __init__(self):
        self._step = 0
        self._queue: asyncio.Queue = asyncio.Queue()
        for item in self.SCRIPT:
            self._queue.put_nowait(item)

    async def send_audio(self, pcm: bytes) -> None:
        pass  # mock ignores input

    async def send_frame(self, jpeg: bytes) -> None:
        pass

    async def receive(self):
        """Yields (kind, payload) tuples mimicking real session output."""
        while not self._queue.empty():
            await asyncio.sleep(0.1)
            yield await self._queue.get()

    async def close(self) -> None:
        pass


# ── Real Gemini Live session ─────────────────────────────────────────────────

class GeminiLiveSession:
    """Wraps google-genai Live API session for audio+video streaming."""

    def __init__(self, keyed_client: Any, model: str, system_prompt: str, language: str):
        self._client = keyed_client
        self._model = model
        self._system_prompt = system_prompt
        self._language = language
        self._session = None
        self._ctx = None

    async def __aenter__(self) -> "GeminiLiveSession":
        from google.genai import types

        mark_view_decl = types.FunctionDeclaration(
            name="mark_view",
            description="Call when you have clearly seen the required view in the camera frames.",
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "view": types.Schema(
                        type="STRING",
                        enum=["code", "front", "sides", "top", "inside_ceiling", "landmark"],
                        description="Which view has been confirmed.",
                    )
                },
                required=["view"],
            ),
        )
        finish_decl = types.FunctionDeclaration(
            name="finish_capture",
            description="Call when all views are confirmed and the session is complete.",
            parameters=types.Schema(type="OBJECT", properties={}),
        )

        lang_bcp = {"hi": "hi-IN", "en": "en-IN", "bn": "bn-IN"}.get(self._language, "hi-IN")

        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=self._system_prompt,
            speech_config=types.SpeechConfig(language_code=lang_bcp),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            tools=[types.Tool(function_declarations=[mark_view_decl, finish_decl])],
        )

        self._ctx = self._client.aio.live.connect(model=self._model, config=config)
        self._session = await self._ctx.__aenter__()

        # Guide speaks first
        from google.genai import types as t
        await self._session.send_client_content(
            turns=t.Content(role="user", parts=[t.Part(text="The borrower has joined. Begin now.")]),
            turn_complete=True,
        )
        return self

    async def __aexit__(self, *args) -> None:
        if self._ctx:
            try:
                await self._ctx.__aexit__(*args)
            except Exception:
                pass

    async def send_audio(self, pcm: bytes) -> None:
        from google.genai import types
        await self._session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
        )

    async def send_frame(self, jpeg: bytes) -> None:
        from google.genai import types
        await self._session.send_realtime_input(
            video=types.Blob(data=jpeg, mime_type="image/jpeg")
        )

    async def receive(self):
        """Yields (kind, payload) until the turn ends."""
        async for r in self._session.receive():
            # Audio output
            sc = getattr(r, "server_content", None)
            if sc:
                mt = getattr(sc, "model_turn", None)
                if mt:
                    for part in getattr(mt, "parts", []):
                        idata = getattr(part, "inline_data", None)
                        if idata and idata.data:
                            yield ("audio", idata.data)
                # Transcription caption
                ot = getattr(sc, "output_transcription", None)
                if ot and getattr(ot, "text", None):
                    yield ("caption", ot.text)
                # Interrupted signal
                if getattr(sc, "interrupted", False):
                    yield ("interrupted", None)
                    return

            # Tool calls
            tc = getattr(r, "tool_call", None)
            if tc:
                for fc in getattr(tc, "function_calls", []):
                    name = fc.name
                    args = dict(fc.args) if fc.args else {}
                    if name == "mark_view":
                        view_code = args.get("view", "front")
                        yield ("view", view_code)
                    elif name == "finish_capture":
                        yield ("done", None)
                    # Send tool response
                    from google.genai import types
                    await self._session.send_tool_response(
                        function_responses=[
                            types.FunctionResponse(id=fc.id, name=name, response={"ok": True})
                        ]
                    )


class _GuideAudioRecorder:
    """Optional, off by default: keeps what the guide said, placed in time the way the phone plays it, so a demo
    recording can carry the real voice. Enabled only with NIRMAAN_LIVE_RECORD_AUDIO=true on a local server."""

    RATE = 24000

    def __init__(self, settings, visit_id: str) -> None:
        self.path = Path(settings.data_dir) / "live_audio" / f"{visit_id}.wav"
        self.start = time.time()
        self.chunks: list[tuple[float, bytes]] = []

    def add(self, pcm: bytes) -> None:
        self.chunks.append((time.time() - self.start, pcm))

    def save(self) -> None:
        import wave

        if not self.chunks:
            return
        play_at = 0.0
        placed: list[tuple[int, bytes]] = []
        for t, pcm in self.chunks:
            play_at = max(play_at, t + 0.03)
            placed.append((int(play_at * self.RATE) * 2, pcm))
            play_at += len(pcm) / 2 / self.RATE
        total = max(off + len(p) for off, p in placed)
        buf = bytearray(total)
        for off, p in placed:
            buf[off:off + len(p)] = p
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(self.path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(bytes(buf))
        self.path.with_suffix(".json").write_text(json.dumps({"start_epoch": self.start}))


# ── WebSocket handler ─────────────────────────────────────────────────────────

async def live_ws_handler(
    websocket: WebSocket,
    visit: Visit,
    borrower_name: str,
    language: str,
    settings,
) -> None:
    """Main WebSocket handler for the live voice guide proxy."""
    await websocket.accept()

    has_key = bool(settings.gemini_api_key and settings.gemini_api_key.strip())

    system_prompt = guide_prompt(
        borrower_name=borrower_name,
        challenge_code=visit.challenge_code,
        language=language,
    )

    async def _send_json(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:
            pass

    recorder = _GuideAudioRecorder(settings, visit.id) if getattr(settings, "live_record_audio", False) else None

    async def _send_audio(pcm: bytes) -> None:
        if recorder:
            recorder.add(pcm)
        try:
            await websocket.send_bytes(b"\x01" + pcm)
        except Exception:
            pass

    if not has_key:
        # Scripted mock guide
        logger.info("No API key — using mock guide for visit %s", visit.id)
        session = MockGuideSession()
        try:
            async for kind, payload in session.receive():
                if kind == "audio":
                    await _send_audio(payload)
                elif kind == "caption":
                    await _send_json({"type": "caption", "who": "guide", "text": payload})
                elif kind == "view":
                    await _send_json({"type": "view", "view": payload})
                elif kind == "done":
                    await _send_json({"type": "done"})
                    break
                elif kind == "interrupted":
                    await _send_json({"type": "interrupted"})
        except WebSocketDisconnect:
            pass
        return

    # Real Gemini Live
    from google import genai
    from google.genai import types

    keyed = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(api_version="v1beta", timeout=90_000),
    )

    phone_to_model: asyncio.Queue[bytes | str | None] = asyncio.Queue()
    finished = asyncio.Event()

    async def _receive_from_phone():
        """Reads binary/text frames from the phone and queues them."""
        try:
            while not finished.is_set():
                try:
                    msg = await asyncio.wait_for(websocket.receive(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if "bytes" in msg:
                    await phone_to_model.put(msg["bytes"])
                elif "text" in msg:
                    try:
                        d = json.loads(msg["text"])
                        if d.get("type") == "stop":
                            await phone_to_model.put(None)  # sentinel
                            break
                    except Exception:
                        pass
        except WebSocketDisconnect:
            await phone_to_model.put(None)

    async def _stream_to_model(session_obj: GeminiLiveSession):
        """Dequeues phone frames and forwards to Gemini."""
        while True:
            item = await phone_to_model.get()
            if item is None:
                break
            if isinstance(item, bytes) and len(item) >= 1:
                tag = item[0]
                payload = item[1:]
                if tag == 0x01:
                    await session_obj.send_audio(payload)
                elif tag == 0x02:
                    await session_obj.send_frame(payload)

    async def _run_session():
        try:
            async with GeminiLiveSession(keyed, settings.model_live, system_prompt, language) as session_obj:
                recv_task = asyncio.create_task(_receive_from_phone())
                stream_task = asyncio.create_task(_stream_to_model(session_obj))

                try:
                    # Loop: each call to receive() covers one turn
                    while not finished.is_set():
                        async for kind, payload in session_obj.receive():
                            if kind == "audio":
                                await _send_audio(payload)
                            elif kind == "caption":
                                await _send_json({"type": "caption", "who": "guide", "text": payload})
                            elif kind == "view":
                                await _send_json({"type": "view", "view": payload})
                            elif kind == "done":
                                await _send_json({"type": "done"})
                                finished.set()
                                break
                            elif kind == "interrupted":
                                await _send_json({"type": "interrupted"})
                        if finished.is_set():
                            break
                finally:
                    finished.set()
                    recv_task.cancel()
                    stream_task.cancel()
                    try:
                        await recv_task
                    except asyncio.CancelledError:
                        pass
                    try:
                        await stream_task
                    except asyncio.CancelledError:
                        pass
        except WebSocketDisconnect:
            logger.info("Phone disconnected from live session for visit %s", visit.id)
        except Exception as ex:
            logger.exception("Live session error for visit %s: %s", visit.id, ex)
            await _send_json({"type": "error", "message": "The voice guide stopped. Keep filming, then tap finish."})

    try:
        await _run_session()
    finally:
        if recorder:
            recorder.save()

