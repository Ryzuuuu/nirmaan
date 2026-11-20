from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import tempfile
import time
from typing import Any

from app.ai import AI
from app.blobs import BlobStore
from app.config import Settings
from app.decision import DecisionInputs, decide, haversine_m
from app.frames import (
    nearest_frame,
    sample_video,
    select_keyframes,
    select_sceptic_stills,
    to_jpeg,
)
from app.models import (
    AuditEvent,
    BorrowerMessage,
    Decision,
    Evidence,
    JudgeResult,
    Lesson,
    MatchResult,
    PreCheck,
    Quality,
    Review,
    SceptoResult,
    Visit,
    VisitDossier,
    now,
    stage_index,
)
from app.prompts import (
    borrower_message_prompt,
    gemma_precheck_prompt,
    judge_prompt,
    sceptic_prompt,
    second_opinion_prompt,
)
from app.skills import load_lender_skill
from app.store import Repo

logger = logging.getLogger("nirmaan.pipeline")


@dataclass
class Services:
    settings: Settings
    repo: Repo
    blobs: BlobStore
    ai: AI
    sink: Any = None


async def analyze_visit(
    services: Services,
    visit_id: str,
    case_id: str | None = None,
) -> Visit:
    """Core analysis pipeline for Nirmaan site inspection videos.
    Builds a structured VisitDossier step by step, saves the decision and sets status='decided'
    as soon as decide() returns, and then generates up to 2 Nano Banana evidence annotations
    and the structured BorrowerMessage in parallel.
    """
    settings = services.settings
    repo = services.repo
    blobs = services.blobs
    ai = services.ai

    visit = repo.get_visit(visit_id)
    if not visit:
        raise ValueError(f"Visit {visit_id} not found")

    target_case_id = case_id or visit.case_id
    case = repo.get_case(target_case_id)
    if not case:
        raise ValueError(f"Case {target_case_id} not found for visit {visit_id}")

    visit.status = "analyzing"
    visit.started_at = now()
    repo.save_visit(visit)
    repo.save_event(
        AuditEvent(
            id=f"ev_start_{visit.id}_{int(time.time())}",
            case_id=target_case_id,
            visit_id=visit.id,
            actor="pipeline",
            type="analysis_started",
            detail={"required_stage": visit.required_stage},
        )
    )

    timings: dict[str, float] = {}
    usage: dict[str, Any] = {}
    total_start = time.time()
    temp_video_file: Path | None = None

    dossier = VisitDossier(
        visit_id=visit.id,
        case_id=target_case_id,
        required_stage=visit.required_stage,
        challenge_code=visit.challenge_code,
        has_anchor=bool(case.anchor_visit_id),
        plan_floors=case.plan_facts.floors_approved if case.plan_facts else None,
        geo_shared=bool(visit.geo),
    )

    try:
        async with asyncio.timeout(settings.analysis_timeout):
            skill_path = settings.skills_dir / case.skill_id
            if not skill_path.exists():
                skill_path = settings.skills_dir / "lender-default"
            skill = load_lender_skill(skill_path)
            policy = skill.policy
            recent_lessons = repo.recent_lessons(visit.lender_id, limit=settings.lessons_in_prompt)

            # 1. Resolve video file path
            video_key = visit.video_key
            if not video_key:
                raise ValueError("Visit has no video_key uploaded")

            local_video_path = blobs.get_path(video_key)
            if not local_video_path or not local_video_path.is_file():
                data_tuple = blobs.get(video_key)
                if not data_tuple:
                    raise FileNotFoundError(f"Blob not found for video_key: {video_key}")
                data_bytes, mime = data_tuple
                ext = (
                    ".mp4"
                    if ("mp4" in (visit.video_mime or mime or "").lower() or video_key.lower().endswith(".mp4"))
                    else ".webm"
                )
                tf = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
                tf.write(data_bytes)
                tf.close()
                temp_video_file = Path(tf.name)
                local_video_path = temp_video_file

            # 2. Overlap upload and frame sampling
            t0 = time.time()

            async def _timed_upload():
                tu = time.time()
                gcs_uri = blobs.gcs_uri(video_key) if hasattr(blobs, "gcs_uri") else None
                ref = await ai.upload_video(
                    local_video_path, mime_type=visit.video_mime or "video/webm", gcs_uri=gcs_uri
                )
                timings["upload"] = round(time.time() - tu, 2)
                return ref

            async def _timed_sample():
                ts = time.time()
                res = await asyncio.to_thread(sample_video, local_video_path, 1.0)
                timings["sample"] = round(time.time() - ts, 2)
                return res

            video_ref, (sampled_frames, quality) = await asyncio.gather(_timed_upload(), _timed_sample())
            timings["upload_and_sample"] = round(time.time() - t0, 2)

            if not sampled_frames:
                raise ValueError("No frames could be sampled from the uploaded video")

            dossier.record("quality", "opencv", True, timings["sample"], output=quality)

            # 3. Select keyframes and sceptic stills
            keyframes = select_keyframes(sampled_frames, count=6)
            keyframe_bytes = [to_jpeg(kf.frame, quality=85) for kf in keyframes]
            sceptic_stills = select_sceptic_stills(sampled_frames, count=4)

            # 4. In parallel: judge, sceptic, embeddings, Gemma precheck (with per-step timings)
            t1 = time.time()
            j_prompt = judge_prompt(
                skill, lessons=recent_lessons, challenge_code=dossier.challenge_code
            )
            s_prompt = sceptic_prompt(challenge_code=dossier.challenge_code)
            p_prompt = gemma_precheck_prompt()

            async def _run_judge():
                tj = time.time()
                res, u = await ai.judge(video_ref, j_prompt)
                el = round(time.time() - tj, 2)
                timings["judge"] = el
                usage["judge"] = u
                dossier.record("judge", u.get("model", "unknown"), True, el, usage=u, output=res)

            async def _run_sceptic():
                ts = time.time()
                res, u = await ai.sceptic(video_ref, sceptic_stills, s_prompt)
                el = round(time.time() - ts, 2)
                timings["sceptic"] = el
                usage["sceptic"] = u
                dossier.record("sceptic", u.get("model", "unknown"), True, el, usage=u, output=res)

            async def _run_embed():
                te = time.time()
                vecs, u = await ai.embed_images(keyframe_bytes)
                el = round(time.time() - te, 2)
                timings["embeddings"] = el
                usage["embeddings"] = u
                dossier.record("embeddings", u.get("model", "unknown"), True, el, usage=u, output={"count": len(vecs)})
                return vecs

            async def _run_precheck():
                tp = time.time()
                res, u = await ai.precheck(keyframe_bytes[:3], p_prompt)
                el = round(time.time() - tp, 2)
                timings["precheck"] = el
                usage["precheck"] = u
                ok_flag = u.get("model") != "gemma_skipped"
                dossier.record("precheck", u.get("model", "gemma_skipped"), ok_flag, el, usage=u, output=res)

            _, _, embeddings, _ = await asyncio.gather(
                _run_judge(),
                _run_sceptic(),
                _run_embed(),
                _run_precheck(),
            )
            timings["parallel_analysis"] = round(time.time() - t1, 2)

            # 5. Independent Gemma 4 second opinion on 8 full-res keyframes (reads judge from dossier)
            judge_from_dossier = dossier.get_output("judge", JudgeResult)
            judge_step = dossier.get_step("judge")
            judge_model_used = judge_step.model if judge_step else None

            if (
                judge_from_dossier is not None
                and policy.second_opinion_above <= judge_from_dossier.confidence <= policy.second_opinion_below
            ):
                t2 = time.time()
                so_kfs = select_keyframes(sampled_frames, count=8)
                so_bytes = [to_jpeg(kf.frame, quality=88) for kf in so_kfs]
                so_prompt = second_opinion_prompt(
                    skill, timestamps=[kf.timestamp_str for kf in so_kfs]
                )
                try:
                    so_res, so_use = await ai.second_opinion(
                        so_bytes, so_prompt, exclude_model=judge_model_used
                    )
                    el_so = round(time.time() - t2, 2)
                    timings["second_opinion"] = el_so
                    usage["second_opinion"] = so_use
                    dossier.record(
                        "second_opinion",
                        so_use.get("model", "gemma-4-31b-it"),
                        True,
                        el_so,
                        usage=so_use,
                        output=so_res,
                    )
                except Exception as so_ex:
                    el_so = round(time.time() - t2, 2)
                    timings["second_opinion"] = el_so
                    logger.warning("Independent second opinion failed: %s", so_ex)
                    dossier.record(
                        "second_opinion",
                        "gemma_unavailable",
                        False,
                        el_so,
                        output=str(so_ex),
                    )

            # 6. Matching via repo.match_frames
            tm = time.time()
            distance_m = None
            if (
                case.plot_lat is not None
                and case.plot_lng is not None
                and visit.geo is not None
            ):
                distance_m = haversine_m(visit.geo, case.plot_lat, case.plot_lng)

            match_res = repo.match_frames(
                case_id=target_case_id,
                query_embeddings=embeddings,
                exclude_visit_id=visit.id,
                distance_m=distance_m,
            )
            repo.save_embeddings(visit.id, target_case_id, embeddings)
            timings["match"] = round(time.time() - tm, 2)
            dossier.record("match", "repo_match", True, timings["match"], output=match_res)

            # 7. Pure code decision rule reading exclusively from the dossier
            td = time.time()
            inputs = DecisionInputs.from_dossier(dossier)
            decision = decide(inputs, policy)
            timings["decision"] = round(time.time() - td, 2)
            dossier.record("decision", "decision_engine", True, timings["decision"], output=decision)

            # 8. Save decision and set status='decided' immediately!
            decision_seconds = round(time.time() - total_start, 2)
            timings["decision_ready_s"] = decision_seconds
            timings["total"] = decision_seconds
            timings["total_s"] = decision_seconds

            # Prepare initial raw keyframes for the top 2 evidence items before annotation
            ev_candidates = (judge_from_dossier.evidence or [])[:2] if judge_from_dossier else []
            prepared_ev: list[tuple[int, Any, bytes, str]] = []
            initial_evidence: list[Evidence] = []
            for idx, ev_item in enumerate(ev_candidates):
                matched_f = nearest_frame(sampled_frames, ev_item.timestamp)
                if not matched_f:
                    continue
                raw_jpg = to_jpeg(matched_f.frame, quality=85)
                raw_key = f"evidence_{visit.id}_{idx}_raw.jpg"
                blobs.save(raw_key, raw_jpg, mime_type="image/jpeg")
                prepared_ev.append((idx, ev_item, raw_jpg, raw_key))
                initial_evidence.append(
                    Evidence(
                        element=ev_item.element,
                        timestamp=ev_item.timestamp,
                        note=ev_item.note,
                        frame_key=raw_key,
                        annotated_key=None,
                    )
                )

            visit.judge = dossier.get_output("judge", JudgeResult)
            visit.second_opinion = dossier.get_output("second_opinion", JudgeResult)
            visit.sceptic = dossier.get_output("sceptic", SceptoResult)
            visit.precheck = dossier.get_output("precheck", PreCheck)
            visit.match = dossier.get_output("match", MatchResult)
            visit.quality = dossier.get_output("quality", Quality)
            visit.decision = decision
            visit.evidence = initial_evidence
            visit.dossier = dossier
            visit.usage = dict(usage)
            visit.timings = dict(timings)
            visit.status = "decided"
            visit.decided_at = now()
            visit.error = None

            if decision.outcome == "release":
                reached = decision.stage or visit.required_stage
                if stage_index(reached) > stage_index(case.current_stage):
                    case.current_stage = reached
                    repo.save_case(case)

            repo.save_visit(visit)
            await _publish(services, "visit.decided", case, visit)

            # 9. After decision is saved: generate at most 2 Nano Banana annotations (in parallel)
            #    and the structured BorrowerMessage (in parallel), plus release video upload.
            t3 = time.time()

            async def _annotate_single(idx: int, ev_item: Any, raw_jpg: bytes, raw_key: str) -> Evidence:
                ta = time.time()
                annotated_jpg, ann_use = await ai.annotate(raw_jpg, ev_item.element)
                el_a = round(time.time() - ta, 2)
                ann_key = f"evidence_{visit.id}_{idx}_ann.jpg"
                blobs.save(ann_key, annotated_jpg, mime_type="image/jpeg")
                usage[f"annotate_{idx}"] = ann_use
                timings[f"annotate_{idx}"] = el_a
                ev_obj = Evidence(
                    element=ev_item.element,
                    timestamp=ev_item.timestamp,
                    note=ev_item.note,
                    frame_key=raw_key,
                    annotated_key=ann_key,
                )
                dossier.record(
                    f"annotate_{idx}",
                    ann_use.get("model", "local_opencv"),
                    True,
                    el_a,
                    usage=ann_use,
                    output=ev_obj,
                )
                return ev_obj

            async def _process_evidence() -> list[Evidence]:
                te_all = time.time()
                if not prepared_ev:
                    timings["evidence"] = 0.0
                    return []
                items = await asyncio.gather(
                    *[_annotate_single(idx, ev_item, raw_jpg, raw_key) for idx, ev_item, raw_jpg, raw_key in prepared_ev]
                )
                timings["evidence"] = round(time.time() - te_all, 2)
                return list(items)

            async def _process_borrower_msg() -> BorrowerMessage:
                tb = time.time()
                decision_from_dossier = dossier.get_output("decision", Decision) or decision
                b_prompt = borrower_message_prompt(
                    outcome=decision_from_dossier.outcome,
                    stage=decision_from_dossier.stage or dossier.required_stage,
                    missing=judge_from_dossier.missing_for_next_stage if judge_from_dossier else [],
                    language=case.language,
                )
                msg_chain = [settings.model_borrower_message] + settings.model_text_chain
                bm, b_use = await ai.borrower_message(b_prompt, language=case.language, model_chain=msg_chain)
                el_b = round(time.time() - tb, 2)
                timings["borrower_message"] = el_b
                usage["borrower_message"] = b_use
                dossier.record(
                    "borrower_message",
                    b_use.get("model", "unknown"),
                    True,
                    el_b,
                    usage=b_use,
                    output=bm,
                )
                return bm

            evidence_items, borrower_msg_obj, _ = await asyncio.gather(
                _process_evidence(),
                _process_borrower_msg(),
                ai.release(video_ref),
            )
            timings["evidence_and_message"] = round(time.time() - t3, 2)

            # 10. Update visit with completed evidence, borrower message, and full dossier
            visit.evidence = evidence_items
            visit.borrower_message = borrower_msg_obj.text
            visit.usage = dict(usage)
            visit.timings = dict(timings)
            visit.dossier = dossier
            repo.save_visit(visit)

            repo.save_event(
                AuditEvent(
                    id=f"ev_done_{visit.id}_{int(time.time())}",
                    case_id=target_case_id,
                    visit_id=visit.id,
                    actor="pipeline",
                    type="analysis_completed",
                    detail={
                        "outcome": decision.outcome,
                        "stage": decision.stage,
                        "confidence": decision.confidence,
                        "seconds": timings["total_s"],
                    },
                )
            )
            return visit

    except Exception as ex:
        err_msg = f"Analysis failed: {ex}"
        logger.exception("Error analyzing visit %s: %s", visit_id, ex)
        visit.status = "failed"
        visit.error = err_msg
        visit.dossier = dossier
        repo.save_visit(visit)
        repo.save_event(
            AuditEvent(
                id=f"ev_err_{visit.id}_{int(time.time())}",
                case_id=target_case_id,
                visit_id=visit.id,
                actor="pipeline",
                type="analysis_failed",
                detail={"error": err_msg},
            )
        )
        raise
    finally:
        if temp_video_file and temp_video_file.exists():
            try:
                temp_video_file.unlink()
            except Exception:
                pass


async def _publish(services: Services, event: str, case: Any, visit: Visit) -> None:
    from app.integrations import publish_decision

    try:
        await publish_decision(services, event, case, visit)
    except Exception as ex:  # integrations must never break a decision
        logger.warning("Publishing %s failed: %s", event, ex)


def apply_review(
    services: Services,
    visit_id: str,
    review: Review,
    actor: str = "engineer",
) -> Visit:
    """Applies an engineer review override to a visit, updates case state,
    and stores a Lesson for continuous learning.
    """
    repo = services.repo
    visit = repo.get_visit(visit_id)
    if not visit:
        raise ValueError(f"Visit {visit_id} not found")

    case = repo.get_case(visit.case_id)
    if not case:
        raise ValueError(f"Case {visit.case_id} not found")

    engine_stage = visit.decision.stage if visit.decision else None
    engine_outcome = visit.decision.outcome if visit.decision else None

    visit.review = review
    visit.status = "reviewed"
    if visit.decision:
        visit.decision.outcome = review.outcome
        visit.decision.decided_by = "engineer"
        if review.note:
            visit.decision.reasons = [review.note]

    if review.set_anchor:
        case.anchor_visit_id = visit.id

    if review.outcome == "release":
        reached = (
            visit.decision.stage if visit.decision and visit.decision.stage else visit.required_stage
        )
        best = reached if stage_index(reached) >= stage_index(visit.required_stage) else visit.required_stage
        if stage_index(best) > stage_index(case.current_stage):
            case.current_stage = best

    repo.save_case(case)
    repo.save_visit(visit)

    lesson = Lesson(
        id=f"les_{visit.id}_{int(time.time())}",
        lender_id=visit.lender_id,
        visit_id=visit.id,
        required_stage=visit.required_stage,
        engine_stage=engine_stage,
        engine_outcome=engine_outcome,
        engineer_outcome=review.outcome,
        note=review.note,
    )
    repo.add_lesson(lesson)

    repo.save_event(
        AuditEvent(
            id=f"ev_rev_{visit.id}_{int(time.time())}",
            case_id=case.id,
            visit_id=visit.id,
            actor=actor,
            type="review_applied",
            detail=review.model_dump(mode="json"),
        )
    )

    return visit
