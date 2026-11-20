from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from pathlib import Path
from typing import Any, Protocol, Sequence

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import Settings
from app.frames import label_frame, local_embedding, recompress
from app.models import (
    BorrowerMessage,
    JudgeResult,
    PlanFacts,
    PreCheck,
    SceptoResult,
    SecondOpinionResult,
    ViewsPresent,
)

logger = logging.getLogger("nirmaan.ai")

VERTEX_INLINE_LIMIT = 18 * 1024 * 1024


def _clean_json_text(raw: str) -> str:
    """Extracts the outer JSON object from model text using string indices (no regex)."""
    s = (raw or "").strip()
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end >= start:
        return s[start : end + 1]
    return s


class AI(Protocol):
    async def upload_video(
        self, file_path: Path | str, mime_type: str = "video/webm", gcs_uri: str | None = None
    ) -> Any: ...
    async def judge(self, video_ref: Any, prompt: str, chain: list[str] | None = None) -> tuple[JudgeResult, dict]: ...
    async def second_opinion(
        self, keyframes: list[bytes], prompt: str, exclude_model: str | None = None
    ) -> tuple[SecondOpinionResult, dict]: ...
    async def sceptic(self, video_ref: Any, stills: list[bytes], prompt: str) -> tuple[SceptoResult, dict]: ...
    async def embed_images(self, images: list[bytes]) -> tuple[list[list[float]], dict]: ...
    async def precheck(self, keyframes: list[bytes], prompt: str) -> tuple[PreCheck, dict]: ...
    async def annotate(self, image_bytes: bytes, element: str) -> tuple[bytes, dict]: ...
    async def borrower_message(
        self, prompt: str, language: str = "hi", model_chain: list[str] | None = None
    ) -> tuple[BorrowerMessage, dict]: ...
    async def text(self, prompt: str, model_chain: list[str] | None = None) -> tuple[str, dict]: ...
    async def read_plan(self, file_bytes: bytes, mime_type: str, prompt: str) -> tuple[PlanFacts, dict]: ...
    async def copilot(
        self, system: str, history: list[dict], question: str, tools: list[Any] | None = None
    ) -> tuple[str, dict]: ...
    async def release(self, video_ref: Any) -> None: ...


def _extract_retry_delay(err_msg: str) -> float | None:
    """Extracts suggested retry delay in seconds from error message if present."""
    match = re.search(r"retry\s+(?:in|after)\s+([0-9]+(?:\.[0-9]+)?)\s*s", err_msg, re.IGNORECASE)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    return None


def _is_timeout(ex: Exception) -> bool:
    """Detects timeouts by exception class name or message."""
    cls_name = ex.__class__.__name__.lower()
    msg = str(ex).lower()
    return "timeout" in cls_name or "timed out" in msg or "deadline" in msg


class GeminiAI:
    """Production Gemini AI client featuring intelligent model routing, fallback chains,
    cooldown management, and token tracking.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.use_vertex = settings.use_vertex

        # Initialize Vertex AI client if enabled
        if self.use_vertex:
            self.vertex = genai.Client(
                vertexai=True,
                project=settings.gcp_project,
                location=settings.vertex_location,
                http_options=types.HttpOptions(timeout=90_000),
            )
        else:
            self.vertex = None

        # Keyed client (required for Gemma & Gemini Live, and all models in Plan B)
        api_key = settings.gemini_api_key or ""
        self.keyed = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=90_000),
        )

        # Primary client for standard generation
        self.primary_client = self.vertex if self.use_vertex else self.keyed

        # Router state
        self._dead_models: set[str] = set()
        self._cooldowns: dict[str, float] = {}

    def _get_active_chain(self, models: list[str]) -> list[str]:
        """Filters out permanently skipped models and sorts cooldown models to the end."""
        now = time.time()
        # Clean expired cooldowns
        self._cooldowns = {m: exp for m, exp in self._cooldowns.items() if exp > now}

        valid = [m for m in models if m not in self._dead_models]
        if not valid:
            # If all were marked dead, reset dead set to allow emergency retries
            self._dead_models.clear()
            valid = list(models)

        # Active models first, followed by cooldown models sorted by earliest expiry
        active = [m for m in valid if m not in self._cooldowns]
        cooldown = [m for m in valid if m in self._cooldowns]
        cooldown.sort(key=lambda m: self._cooldowns[m])

        return active + cooldown

    async def _execute_with_router(
        self,
        chain: list[str],
        client_fn: Any,
        description: str = "request",
    ) -> tuple[Any, dict]:
        """Executes an API call across a chain of models according to the routing rules."""
        active_chain = self._get_active_chain(chain)
        if not active_chain:
            raise RuntimeError(f"No available models in chain for {description}")

        last_ex: Exception | None = None
        n_models = len(active_chain)

        for i, model in enumerate(active_chain):
            if i > 0 and model in self._dead_models:
                continue
            if i > 0 and model in self._cooldowns and self._cooldowns[model] > time.time():
                has_fresh = any(
                    m not in self._dead_models and self._cooldowns.get(m, 0) <= time.time()
                    for m in active_chain[i + 1 :]
                )
                if has_fresh:
                    continue

            is_last = (i == n_models - 1)
            normal_max_attempts = 3 if is_last else 2
            attempt = 0

            while True:
                t_att = time.time()
                try:
                    # 90s timeout per attempt
                    resp = await asyncio.wait_for(client_fn(model), timeout=self.settings.request_timeout)
                    elapsed_s = round(time.time() - t_att, 2)
                    logger.info(
                        "step=%s model=%s attempt=%d outcome=ok seconds=%.2f",
                        description,
                        model,
                        attempt + 1,
                        elapsed_s,
                    )

                    # Extract usage tokens if available
                    usage = {"model": model, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
                    if hasattr(resp, "usage_metadata") and resp.usage_metadata:
                        um = resp.usage_metadata
                        usage["input_tokens"] = getattr(um, "prompt_token_count", 0) or 0
                        usage["output_tokens"] = getattr(um, "candidates_token_count", 0) or 0
                        usage["total_tokens"] = getattr(um, "total_token_count", 0) or 0

                    return resp, usage

                except Exception as ex:
                    elapsed_s = round(time.time() - t_att, 2)
                    last_ex = ex
                    err_msg = str(ex)
                    cls_name = ex.__class__.__name__

                    # 1. Zero quota or 404: skip model for the rest of the process
                    is_zero_quota = "limit: 0" in err_msg or "perday" in err_msg.lower()
                    is_not_found = "404" in err_msg or "not found" in err_msg.lower()
                    is_429 = (
                        not is_zero_quota
                        and (
                            "429" in err_msg
                            or "resource_exhausted" in err_msg.lower()
                            or "resource exhausted" in err_msg.lower()
                        )
                    )

                    outcome_tag = "429" if is_429 else ("404" if is_not_found else ("quota0" if is_zero_quota else cls_name))
                    logger.info(
                        "step=%s model=%s attempt=%d outcome=%s seconds=%.2f",
                        description,
                        model,
                        attempt + 1,
                        outcome_tag,
                        elapsed_s,
                    )

                    if is_zero_quota or is_not_found:
                        logger.warning(
                            "Model %s skipped permanently (quota 0 or 404): %s",
                            model,
                            err_msg[:120],
                        )
                        self._dead_models.add(model)
                        break  # Move to next model in chain immediately

                    # 2. 429 burst limit: retry same model twice with 3s and 8s backoff + jitter, then cooldown
                    if is_429:
                        backoffs_429 = [3.0, 8.0]
                        if attempt < len(backoffs_429):
                            delay_s = backoffs_429[attempt] + random.uniform(0.05, 0.45)
                            await asyncio.sleep(delay_s)
                            attempt += 1
                            continue
                        cd_s = 900.0 if description == "argon_probe" else float(self.settings.cooldown or 60.0)
                        logger.warning(
                            "Model %s cooldown (%ss) after 429 retries exhausted (%s)",
                            model,
                            cd_s,
                            description,
                        )
                        self._cooldowns[model] = time.time() + cd_s
                        break

                    # 3. Check for retry delay hints (capped at 20 s)
                    retry_sec = _extract_retry_delay(err_msg)
                    if retry_sec:
                        sleep_s = min(20.0, retry_sec)
                        logger.info("Respecting retry hint for %s: sleeping %ss", model, sleep_s)
                        await asyncio.sleep(sleep_s)

                    # 4. Transient errors: 503, 504, connection errors, timeouts
                    is_transient = (
                        "503" in err_msg
                        or "504" in err_msg
                        or "connection" in err_msg.lower()
                        or _is_timeout(ex)
                    )

                    if attempt + 1 < normal_max_attempts:
                        if not retry_sec:
                            await asyncio.sleep(1.0 * (attempt + 1))
                        attempt += 1
                        continue
                    else:
                        if is_transient:
                            cd_s = float(self.settings.cooldown or 60.0)
                            logger.warning(
                                "Model %s cooldown (%ss) after %s: %s (%s)",
                                model,
                                cd_s,
                                cls_name,
                                err_msg[:120],
                                description,
                            )
                            self._cooldowns[model] = time.time() + cd_s
                        break  # Move to next model

        raise RuntimeError(f"All models failed for {description}: {last_ex}") from last_ex

    async def upload_video(
        self, file_path: Path | str, mime_type: str = "video/webm", gcs_uri: str | None = None
    ) -> Any:
        """Prepares the video for the models.
        Vertex AI: the Cloud Storage URI when the video lives in the bucket (no size limit, no re-upload),
        inline bytes for small local files. Gemini API key: the Files API with polling.
        """
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Video file not found at {path}")

        mime_type = (mime_type or "video/webm").split(";")[0].strip() or "video/webm"
        if path.suffix.lower() == ".mp4":
            mime_type = "video/mp4"

        if self.use_vertex:
            if gcs_uri:
                return types.Part(
                    file_data=types.FileData(file_uri=gcs_uri, mime_type=mime_type),
                    video_metadata=types.VideoMetadata(fps=1.0),
                )
            if path.stat().st_size <= VERTEX_INLINE_LIMIT:
                return types.Part(
                    inline_data=types.Blob(data=path.read_bytes(), mime_type=mime_type),
                    video_metadata=types.VideoMetadata(fps=1.0),
                )
            raise ValueError(
                "Video is larger than the inline limit and is not in Cloud Storage. Upload it through the capture link."
            )

        # Plan B: Keyed client via Files API with polling
        upload = await self.keyed.aio.files.upload(
            file=str(path), config={"mime_type": mime_type}
        )

        delay = 1.0
        start = time.time()
        while time.time() - start < 180.0:
            f = await self.keyed.aio.files.get(name=upload.name)
            if f.state.name == "ACTIVE":
                return f
            if f.state.name == "FAILED":
                raise RuntimeError(f"Video processing failed on Files API: {f.error}")
            await asyncio.sleep(delay)
            delay = min(5.0, delay * 1.5)

        raise TimeoutError(f"Video processing on Files API timed out for {path}")

    def _video_part(self, video_ref: Any) -> types.Part:
        """Constructs a Video Part with 1 fps metadata."""
        if isinstance(video_ref, types.Part):
            if not video_ref.video_metadata:
                video_ref.video_metadata = types.VideoMetadata(fps=1.0)
            return video_ref

        if hasattr(video_ref, "uri") and hasattr(video_ref, "mime_type"):
            return types.Part(
                file_data=types.FileData(file_uri=video_ref.uri, mime_type=video_ref.mime_type),
                video_metadata=types.VideoMetadata(fps=1.0),
            )

        if isinstance(video_ref, str) and video_ref.startswith("gs://"):
            return types.Part(
                file_data=types.FileData(file_uri=video_ref, mime_type="video/webm"),
                video_metadata=types.VideoMetadata(fps=1.0),
            )

        # Direct file path
        path = Path(str(video_ref))
        if path.is_file():
            data = path.read_bytes()
            return types.Part.from_bytes(data=data, mime_type="video/webm")

        return types.Part.from_uri(file_uri=str(video_ref), mime_type="video/webm")

    async def judge(
        self,
        video_ref: Any,
        prompt: str,
        chain: list[str] | None = None,
    ) -> tuple[JudgeResult, dict]:
        """Runs construction stage judge with low media resolution and 1 fps."""
        target_chain = chain or self.settings.model_judge_chain
        video_part = self._video_part(video_ref)

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=JudgeResult,
            temperature=0.0,
            seed=7,
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
        )

        async def _call(model: str):
            client = self.primary_client
            return await client.aio.models.generate_content(
                model=model,
                contents=[video_part, prompt],
                config=config,
            )

        resp, usage = await self._execute_with_router(target_chain, _call, "judge")

        if isinstance(resp.parsed, JudgeResult):
            result = resp.parsed
        else:
            result = JudgeResult.model_validate_json(resp.text)
        return result, usage

    async def sceptic(
        self,
        video_ref: Any,
        stills: list[bytes],
        prompt: str,
    ) -> tuple[SceptoResult, dict]:
        """Runs fraud detection sceptic with low resolution video plus 4 full resolution stills."""
        target_chain = self.settings.model_sceptic_chain
        video_part = self._video_part(video_ref)

        still_parts = [
            types.Part.from_bytes(data=s, mime_type="image/jpeg") for s in stills[:4]
        ]
        contents = [video_part] + still_parts + [prompt]

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SceptoResult,
            temperature=0.0,
            seed=7,
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
        )

        async def _call(model: str):
            client = self.primary_client
            return await client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )

        resp, usage = await self._execute_with_router(target_chain, _call, "sceptic")

        if isinstance(resp.parsed, SceptoResult):
            result = resp.parsed
        else:
            result = SceptoResult.model_validate_json(resp.text)
        return result, usage

    async def embed_images(
        self,
        images: list[bytes],
    ) -> tuple[list[list[float]], dict]:
        """Generates 768-dim embeddings for images (batches of at most 4)."""
        if not images:
            return [], {"model": self.settings.model_embedding, "tokens": 0}

        model = self.settings.model_embedding
        dims = self.settings.model_embedding_dims
        client = self.primary_client

        results: list[list[float]] = []
        total_tokens = 0

        # Process at most 4 at once
        batch_size = 4
        for i in range(0, len(images), batch_size):
            chunk = images[i : i + batch_size]
            for img_bytes in chunk:
                part = types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg")
                cfg = types.EmbedContentConfig(output_dimensionality=dims)

                resp = await client.aio.models.embed_content(
                    model=model,
                    contents=[part],
                    config=cfg,
                )
                if hasattr(resp, "embedding") and resp.embedding and resp.embedding.values:
                    results.append(list(resp.embedding.values))
                elif hasattr(resp, "embeddings") and resp.embeddings:
                    results.append(list(resp.embeddings[0].values))
                else:
                    results.append(local_embedding(img_bytes, dims=dims))

        usage = {"model": model, "total_tokens": total_tokens}
        return results, usage

    async def _call_gemma_structured(
        self,
        chain: list[str],
        keyframes: list[bytes],
        prompt: str,
        schema_cls: type[BaseModel],
        step_name: str,
    ) -> tuple[Any, dict]:
        """Calls Gemma via the API key client, validates output with Pydantic (no regex),
        and retries once with the validation error if validation fails.
        """
        parts = [types.Part.from_bytes(data=kf, mime_type="image/jpeg") for kf in keyframes]

        async def _call_initial(model: str):
            return await self.keyed.aio.models.generate_content(
                model=model,
                contents=parts + [prompt],
            )

        resp, usage = await self._execute_with_router(chain, _call_initial, step_name)
        cleaned = _clean_json_text(resp.text or "")
        try:
            parsed = schema_cls.model_validate_json(cleaned)
            return parsed, usage
        except Exception as val_err:
            logger.warning("%s Pydantic validation failed on first try (%s); retrying once", step_name, val_err)
            retry_prompt = (
                f"{prompt}\n\n"
                f"Your previous output failed Pydantic JSON validation with error:\n{val_err}\n"
                f"Reply with ONLY a valid JSON object matching the schema."
            )
            chosen_model = usage.get("model") or chain[0]

            async def _call_retry(model: str):
                return await self.keyed.aio.models.generate_content(
                    model=model,
                    contents=parts + [retry_prompt],
                )

            resp2, usage2 = await self._execute_with_router([chosen_model], _call_retry, f"{step_name}_retry")
            usage["input_tokens"] = usage.get("input_tokens", 0) + usage2.get("input_tokens", 0)
            usage["output_tokens"] = usage.get("output_tokens", 0) + usage2.get("output_tokens", 0)
            usage["total_tokens"] = usage.get("total_tokens", 0) + usage2.get("total_tokens", 0)
            cleaned2 = _clean_json_text(resp2.text or "")
            parsed2 = schema_cls.model_validate_json(cleaned2)
            return parsed2, usage

    async def second_opinion(
        self,
        keyframes: list[bytes],
        prompt: str,
        exclude_model: str | None = None,
    ) -> tuple[SecondOpinionResult, dict]:
        """Independent second opinion on Gemma 4 over 8 full-resolution keyframes via the Gemini API key."""
        raw_chain = getattr(
            self.settings,
            "model_second_opinion_chain",
            ["gemma-4-31b-it", "gemma-4-26b-a4b-it"],
        )
        chain = [
            m
            for m in raw_chain
            if m != exclude_model and "carbon" not in m.lower()
        ]
        if not chain:
            raise RuntimeError("No independent second opinion models available outside judge model")

        result, usage = await self._call_gemma_structured(
            chain=chain,
            keyframes=keyframes[:8],
            prompt=prompt,
            schema_cls=SecondOpinionResult,
            step_name="second_opinion",
        )
        return result, usage

    async def precheck(
        self,
        keyframes: list[bytes],
        prompt: str,
    ) -> tuple[PreCheck, dict]:
        """Runs Gemma keyframe pre-check through the key client with a strict 25s hard limit."""
        chain = [self.settings.model_precheck, self.settings.model_precheck_fallback]
        try:
            precheck, usage = await asyncio.wait_for(
                self._call_gemma_structured(
                    chain=chain,
                    keyframes=keyframes[:3],
                    prompt=prompt,
                    schema_cls=PreCheck,
                    step_name="gemma_precheck",
                ),
                timeout=self.settings.precheck_timeout,
            )
            precheck.model = usage.get("model")
            return precheck, usage
        except Exception as ex:
            logger.warning("Gemma pre-check failed or timed out: %s", ex)

        return (
            PreCheck(
                building_visible=True,
                real_photo=True,
                framing_ok=True,
                note="Gemma pre-check skipped",
                model=None,
            ),
            {"model": "gemma_skipped", "input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        )

    async def annotate(
        self,
        image_bytes: bytes,
        element: str,
    ) -> tuple[bytes, dict]:
        """Annotates construction element using image model chain with local OpenCV fallback."""
        chain = self.settings.model_image_chain
        image_part = types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg")
        prompt = (
            f"Draw one clean rectangle in bright orange around the {element}. "
            f"Add a small label '{element}'. Do not change anything else in the image."
        )

        config = types.GenerateContentConfig(response_modalities=["IMAGE"])

        async def _call(model: str):
            client = self.primary_client
            return await client.aio.models.generate_content(
                model=model,
                contents=[image_part, prompt],
                config=config,
            )

        try:
            resp, usage = await self._execute_with_router(chain, _call, "annotate")
            if resp.candidates and resp.candidates[0].content and resp.candidates[0].content.parts:
                for part in resp.candidates[0].content.parts:
                    if hasattr(part, "inline_data") and part.inline_data and part.inline_data.data:
                        raw_data = part.inline_data.data
                        recompressed = recompress(raw_data, max_dim=1280, quality=80)
                        return recompressed, usage
        except Exception as ex:
            logger.info("Image annotation models failed (%s), using local OpenCV fallback", ex)

        # Fallback to local caption bar with OpenCV
        annotated = label_frame(image_bytes, label=element, element=element)
        return annotated, {"model": "local_opencv", "tokens": 0}

    async def borrower_message(
        self,
        prompt: str,
        language: str = "hi",
        model_chain: list[str] | None = None,
    ) -> tuple[BorrowerMessage, dict]:
        """Generates structured BorrowerMessage via response_schema."""
        chain = model_chain or ([self.settings.model_borrower_message] + self.settings.model_text_chain)
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=BorrowerMessage,
            temperature=0.3,
        )

        async def _call(model: str):
            client = self.primary_client
            return await client.aio.models.generate_content(
                model=model,
                contents=[prompt],
                config=config,
            )

        resp, usage = await self._execute_with_router(chain, _call, "borrower_message")
        if isinstance(resp.parsed, BorrowerMessage):
            result = resp.parsed
        else:
            result = BorrowerMessage.model_validate_json(_clean_json_text(resp.text or ""))
        return result, usage

    async def text(
        self,
        prompt: str,
        model_chain: list[str] | None = None,
    ) -> tuple[str, dict]:
        """Generates borrower text using the structured BorrowerMessage schema."""
        bm, usage = await self.borrower_message(prompt, model_chain=model_chain)
        return bm.text.strip(), usage

    async def read_plan(
        self,
        file_bytes: bytes,
        mime_type: str,
        prompt: str,
    ) -> tuple[PlanFacts, dict]:
        """Extracts structured facts from an approved architectural plan."""
        chain = self.settings.model_judge_chain
        part = types.Part.from_bytes(data=file_bytes, mime_type=mime_type)
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PlanFacts,
            temperature=0.1,
        )

        async def _call(model: str):
            client = self.primary_client
            return await client.aio.models.generate_content(
                model=model,
                contents=[part, prompt],
                config=config,
            )

        resp, usage = await self._execute_with_router(chain, _call, "read_plan")
        if isinstance(resp.parsed, PlanFacts):
            result = resp.parsed
        else:
            result = PlanFacts.model_validate_json(resp.text)
        return result, usage

    async def copilot(
        self,
        system: str,
        history: list[dict],
        question: str,
        tools: list[Any] | None = None,
    ) -> tuple[str, dict]:
        """Copilot over the lender's own data, with automatic function calling on read only tools."""
        contents = [
            types.Content(role=h["role"], parts=[types.Part(text=h["text"])]) for h in history[-10:]
        ]
        contents.append(types.Content(role="user", parts=[types.Part(text=question)]))
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=tools or None,
            temperature=0.2,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=4),
        )

        async def _call(model: str):
            return await self.primary_client.aio.models.generate_content(
                model=model, contents=contents, config=config
            )

        resp, usage = await self._execute_with_router(self.settings.model_copilot_chain, _call, "copilot")
        return (resp.text or "").strip(), usage

    async def probe_argon(self) -> bool:
        """Health probe sending 'Reply OK.' to gemini-4-argon on Vertex.
        When it answers, moves Argon back to first in judge and sceptic chains.
        When it gets a 429 after retries, keeps it out for 15 minutes (900 s).
        Logs each probe as one line.
        """
        t0 = time.time()
        client = self.vertex or self.primary_client

        async def _call(model: str):
            return await client.aio.models.generate_content(
                model=model,
                contents=["Reply OK."],
            )

        try:
            await self._execute_with_router(["gemini-4-argon"], _call, "argon_probe")
            elapsed = round(time.time() - t0, 2)
            self._cooldowns.pop("gemini-4-argon", None)
            self._dead_models.discard("gemini-4-argon")
            for ch in (self.settings.model_judge_chain, self.settings.model_sceptic_chain):
                if "gemini-4-argon" in ch:
                    ch.remove("gemini-4-argon")
                ch.insert(0, "gemini-4-argon")
            logger.info(
                "probe model=gemini-4-argon outcome=ok seconds=%.2f action=promoted_first",
                elapsed,
            )
            return True
        except Exception as ex:
            elapsed = round(time.time() - t0, 2)
            self._cooldowns["gemini-4-argon"] = time.time() + 900.0
            for ch in (self.settings.model_judge_chain, self.settings.model_sceptic_chain):
                if "gemini-3.8-flash" in ch:
                    ch.remove("gemini-3.8-flash")
                    ch.insert(0, "gemini-3.8-flash")
            logger.info(
                "probe model=gemini-4-argon outcome=429_cooldown_15m seconds=%.2f error=%s",
                elapsed,
                ex.__class__.__name__,
            )
            return False

    async def run_argon_probe_loop(self, interval_s: float = 600.0) -> None:
        """Background loop running the Argon health probe every 10 minutes."""
        while True:
            await asyncio.sleep(interval_s)
            try:
                await self.probe_argon()
            except Exception as ex:
                logger.debug("Argon probe loop error: %s", ex)

    async def release(self, video_ref: Any) -> None:
        """Cleans up uploaded video from Files API if applicable."""
        if hasattr(video_ref, "name") and not self.use_vertex:
            try:
                await self.keyed.aio.files.delete(name=video_ref.name)
            except Exception as ex:
                logger.debug("Failed to release Files API upload %s: %s", video_ref.name, ex)


class MockAI:
    """Deterministic Mock AI for testing and offline environments."""

    def __init__(self) -> None:
        self.stage: str = "S3"
        self.confidence: float = 0.92
        self.genuine: bool = True
        self.signals: list[dict[str, str]] = []
        self.code_override: str | None = None
        self.second_opinion_stage: str | None = None
        self.second_opinion_fail: bool = False

    def _extract_code(self, prompt: str) -> str | None:
        if self.code_override is not None:
            return self.code_override
        m = re.search(r"challenge code(?: is)? '([0-9]{3})'", prompt)
        return m.group(1) if m else "542"

    async def upload_video(
        self, file_path: Path | str, mime_type: str = "video/webm", gcs_uri: str | None = None
    ) -> Any:
        return {"name": "mock_video", "path": str(file_path), "mime": mime_type}

    async def judge(
        self,
        video_ref: Any,
        prompt: str,
        chain: list[str] | None = None,
    ) -> tuple[JudgeResult, dict]:
        code = self._extract_code(prompt)
        res = JudgeResult(
            stage=self.stage,
            floors_visible=1,
            confidence=self.confidence,
            evidence=[
                {
                    "element": "Brick masonry walls to lintel height",
                    "timestamp": "00:01",
                    "note": "Perimeter walls constructed with door and window openings",
                }
            ],
            views_present=ViewsPresent(
                front=True,
                sides=True,
                top=True,
                inside_ceiling=True,
                landmark=True,
            ),
            challenge_code_read=code,
            advisory_observations=["Curing moisture visible on mortar"],
            missing_for_next_stage=["Roof slab formwork and reinforcement"],
        )
        return res, {"model": "mock-judge", "input_tokens": 120, "output_tokens": 80, "total_tokens": 200}

    async def second_opinion(
        self,
        keyframes: list[bytes],
        prompt: str,
        exclude_model: str | None = None,
    ) -> tuple[SecondOpinionResult, dict]:
        if self.second_opinion_fail or exclude_model == "gemma-4-31b-it":
            if self.second_opinion_fail:
                raise RuntimeError("No independent second opinion models answered")
        so_stage = self.second_opinion_stage or self.stage
        res = SecondOpinionResult(
            evidence=[
                {
                    "element": "Brick masonry walls to lintel height",
                    "timestamp": "00:01",
                    "note": "Independent keyframe verification of walls and openings",
                }
            ],
            views_present=ViewsPresent(
                front=True,
                sides=True,
                top=True,
                inside_ceiling=True,
                landmark=True,
            ),
            floors_visible=1,
            stage=so_stage,
            confidence=0.88,
            advisory_observations=[],
            missing_for_next_stage=[],
        )
        return res, {"model": "gemma-4-31b-it", "input_tokens": 90, "output_tokens": 60, "total_tokens": 150}

    async def sceptic(
        self,
        video_ref: Any,
        stills: list[bytes],
        prompt: str,
    ) -> tuple[SceptoResult, dict]:
        code = self._extract_code(prompt)
        sigs = (
            self.signals
            if (not self.genuine and self.signals)
            else (
                [{"timestamp": "00:01", "description": "Screen bezel and pixel moire grid detected"}]
                if not self.genuine
                else []
            )
        )
        res = SceptoResult(
            genuine=self.genuine,
            signals=sigs,
            code_seen=code,
            confidence=0.96,
        )
        return res, {"model": "mock-sceptic", "input_tokens": 100, "output_tokens": 50, "total_tokens": 150}

    async def embed_images(
        self,
        images: list[bytes],
    ) -> tuple[list[list[float]], dict]:
        vecs = [local_embedding(img, dims=768) for img in images]
        return vecs, {"model": "mock-embed", "tokens": len(images) * 10}

    async def precheck(
        self,
        keyframes: list[bytes],
        prompt: str,
    ) -> tuple[PreCheck, dict]:
        res = PreCheck(
            building_visible=True,
            real_photo=True,
            framing_ok=True,
            note="Clear construction footage",
            model="mock-gemma",
        )
        return res, {"model": "mock-gemma", "tokens": 50}

    async def annotate(
        self,
        image_bytes: bytes,
        element: str,
    ) -> tuple[bytes, dict]:
        labeled = label_frame(image_bytes, label=element, element=element)
        return labeled, {"model": "mock-annotate", "tokens": 0}

    async def borrower_message(
        self,
        prompt: str,
        language: str = "hi",
        model_chain: list[str] | None = None,
    ) -> tuple[BorrowerMessage, dict]:
        msg = (
            "बधाई हो, आपके निर्माण चरण का सत्यापन पूरा हो गया है। "
            "आपकी अगली ऋण किश्त जल्द ही आपके खाते में जारी कर दी जाएगी। "
            "किसी भी सहायता के लिए अपने ऋण अधिकारी से संपर्क करें।"
        )
        res = BorrowerMessage(text=msg, language=language if language in ("hi", "en", "bn") else "hi")
        return res, {"model": "mock-text", "input_tokens": 25, "output_tokens": 15, "total_tokens": 40}

    async def text(
        self,
        prompt: str,
        model_chain: list[str] | None = None,
    ) -> tuple[str, dict]:
        bm, u = await self.borrower_message(prompt, model_chain=model_chain)
        return bm.text, u

    async def read_plan(
        self,
        file_bytes: bytes,
        mime_type: str,
        prompt: str,
    ) -> tuple[PlanFacts, dict]:
        res = PlanFacts(
            floors_approved=1,
            footprint_shape="rectangular 30x40 ft",
            approx_built_up_sqft=1200.0,
            front_openings=3,
            rooms=["Living Room", "Kitchen", "Bedroom 1", "Bedroom 2", "Toilet"],
            notes="Single-story RCC construction with approved 1200 sqft footprint",
        )
        return res, {"model": "mock-plan", "tokens": 100}

    async def copilot(
        self,
        system: str,
        history: list[dict],
        question: str,
        tools: list[Any] | None = None,
    ) -> tuple[str, dict]:
        summary = next((t for t in (tools or []) if getattr(t, "__name__", "") == "portfolio_summary"), None)
        facts = summary() if summary else {}
        return (
            f"You have {facts.get('loans', 0)} loans and {facts.get('needs_review', 0)} visits waiting for an engineer."
        ), {"model": "mock-copilot", "tokens": 30}

    async def release(self, video_ref: Any) -> None:
        pass


def make_ai(settings: Settings) -> AI:
    """Factory to instantiate AI service.
    Picks MockAI only when there is no key and Vertex is off.
    """
    if (settings.ai or "auto").lower() == "mock":
        return MockAI()
    has_key = bool(settings.gemini_api_key and settings.gemini_api_key.strip())
    if not has_key and not settings.use_vertex:
        return MockAI()
    return GeminiAI(settings)
