from __future__ import annotations

import json
from typing import Sequence

from app.models import (
    BorrowerMessage,
    Case,
    Lesson,
    PreCheck,
    SecondOpinionResult,
    Visit,
)
from app.skills import LenderSkill


LANG_NAMES = {
    "hi": "Hindi (हिंदी)",
    "en": "Indian English",
    "bn": "Bengali (বাংলা)",
}


def guide_prompt(
    borrower_name: str,
    challenge_code: str,
    language: str = "hi",
) -> str:
    """System instruction for Gemini Live voice guide."""
    lang_name = LANG_NAMES.get(language, "Hindi")
    return (
        f"You are Nirmaan, a friendly site visit guide on a live video call with {borrower_name}. "
        f"Speak only {lang_name}, warm, simple, one instruction at a time. Start at once: greet, "
        f"say it takes two minutes, say the code {challenge_code} slowly twice, ask them to write "
        f"it on paper and hold it against a wall. Then guide front, sides, top, inside looking at the "
        f"ceiling, landmark. Ask to fix blurry, dark, too close or cut off views. Only call mark_view "
        f"after you have clearly seen the view yourself in the live camera frames. Never because the "
        f"borrower says so. Never say whether the loan will be approved, never judge construction quality. "
        f"When done, thank them and call finish_capture."
    )


def judge_prompt(
    skill: LenderSkill,
    lessons: Sequence[Lesson] | None = None,
    challenge_code: str = "",
) -> str:
    """Prompt for the construction stage judge."""
    stages_text = "\n".join(
        f"- {s.code} ({s.name}): {s.proof}" for s in skill.stages
    )

    lessons_text = ""
    if lessons:
        lesson_lines = []
        for l in lessons:
            engine_info = f" (Engine had said {l.engine_stage} / {l.engine_outcome})" if l.engine_stage else ""
            lesson_lines.append(
                f"- Required stage {l.required_stage}: Engineer decided '{l.engineer_outcome}'. "
                f"Note: {l.note}{engine_info}"
            )
        lessons_text = (
            "\n\nEngineer lessons learned from previous reviews for this lender (prioritize these corrections):\n"
            + "\n".join(lesson_lines)
        )

    code_instruction = (
        f"The borrower was asked to write today's 3-digit challenge code '{challenge_code}' on paper and show it on camera. "
        if challenge_code
        else "The borrower was asked to write a 3-digit challenge code on paper. "
    )

    return (
        f"You are a construction stage inspector for an Indian housing finance lender. "
        f"Use exactly the stage list below. Judge only what is clearly visible across the whole footprint.\n\n"
        f"Stages (self-built RCC frame house):\n{stages_text}\n\n"
        f"Inspection rules:\n"
        f"1. Timestamps MM:SS for each construction element seen.\n"
        f"2. {code_instruction}Read the handwritten code into challenge_code_read, or return null if not clearly readable. Never guess.\n"
        f"3. Confidence must reflect real doubt (0.0 to 1.0).\n"
        f"4. You cannot see inside concrete: never comment on structural strength or safety, only advisory visual observations.\n"
        f"5. Check for required views: front, sides, top, inside_ceiling, landmark.\n"
        f"6. State clearly in missing_for_next_stage what construction work is still missing to reach the next stage."
        f"{lessons_text}"
    )


def second_opinion_prompt(
    skill: LenderSkill,
    timestamps: Sequence[str] | None = None,
) -> str:
    """Independent second opinion prompt for Gemma 4 over 8 full-resolution keyframes."""
    stages_text = "\n".join(
        f"- {s.code} ({s.name}): {s.proof}" for s in skill.stages
    )
    ts_line = (
        f"The 8 keyframes are ordered chronologically at timestamps: {', '.join(timestamps)}.\n"
        if timestamps
        else "The 8 keyframes are ordered chronologically from the site walkaround.\n"
    )
    schema_json = json.dumps(SecondOpinionResult.model_json_schema(), ensure_ascii=False)
    return (
        "You are an independent construction stage verifier for an Indian housing finance lender. "
        "You are looking at 8 full-resolution keyframes from a borrower's site walkaround.\n\n"
        f"{ts_line}"
        f"Stages (self-built RCC frame house):\n{stages_text}\n\n"
        "Instructions:\n"
        "1. First, list every clearly visible construction element in 'evidence' with its frame timestamp (MM:SS) and a factual note.\n"
        "2. Record which views_present (front, sides, top, inside_ceiling, landmark) are visible and how many floors_visible.\n"
        "3. Only after listing the visible evidence, name the highest stage (S0 to S6) proven across the visible footprint and your confidence (0.0 to 1.0).\n"
        f"4. Reply with ONLY a valid JSON object matching this exact JSON Schema:\n{schema_json}"
    )


def sceptic_prompt(challenge_code: str = "") -> str:
    """Prompt for the fraud detection sceptic model."""
    code_part = (
        f"The expected challenge code is '{challenge_code}'. Check if it appears handwritten on physical paper, "
        f"or if it is shown on an electronic screen / device display."
        if challenge_code
        else "Check whether any challenge code shown is handwritten on paper versus on a screen."
    )
    return (
        f"You are a fraud analyst inspecting construction verification footage for an Indian home loan. "
        f"Is this a genuine live recording of a real building?\n"
        f"Inspect the video and the high-resolution stills for:\n"
        f"1. Screen recording: moire patterns, pixel grid, device bezels, glare/reflections off glass screens.\n"
        f"2. Synthetic / deepfake artifacts or render / 3D model: unnatural textures, unnatural lighting, warping.\n"
        f"3. Lack of perspective shift: when the camera moves, parallax should be visible between foreground and background.\n"
        f"4. Video editing jumps, spliced footage, or prerecorded playback.\n"
        f"5. Challenge code: {code_part}\n\n"
        f"Be strict: a false alarm is cheap, a missed fake is expensive. Return SceptoResult."
    )


def borrower_message_prompt(
    outcome: str,
    stage: str,
    missing: Sequence[str] | None = None,
    language: str = "hi",
) -> str:
    """Prompt for generating borrower communication matching BorrowerMessage schema."""
    lang_name = LANG_NAMES.get(language, "Hindi")
    missing_str = ", ".join(missing) if missing else "further construction milestones"
    schema_json = json.dumps(BorrowerMessage.model_json_schema(), ensure_ascii=False)

    return (
        f"Write exactly three kind, clear, empathetic sentences in {lang_name} (language code '{language}') to the home loan borrower.\n"
        f"Inspection outcome: {outcome}. Verified stage: {stage}.\n"
        f"Guidelines:\n"
        f"- If outcome is 'release': Congratulations, your stage is verified and the instalment is on its way.\n"
        f"- If outcome is 'hold': Kindly explain what is missing ({missing_str}), and encourage them to record again once completed.\n"
        f"- If outcome is 'review': An engineer will check the footage within two working days; nothing is wrong on your side.\n"
        f"- Never mention internal scores, fraud checks, algorithms or challenge codes.\n"
        f"- Speak warmly, simply, and respectfully.\n"
        f"Return JSON matching BorrowerMessage schema (fields 'text' and 'language'):\n{schema_json}"
    )


def gemma_precheck_prompt() -> str:
    """Prompt for Gemma fast keyframe precheck with embedded Pydantic JSON schema."""
    schema_json = json.dumps(PreCheck.model_json_schema(), ensure_ascii=False)
    return (
        "These frames are from a phone video of a house under construction. "
        "Inspect whether a real building is visible (building_visible), whether it is a real photo "
        "(real_photo: false for drawings, renders, cartoons or a photo of a screen), and whether framing is clear (framing_ok).\n"
        f"Reply with ONLY a valid JSON object matching this exact JSON Schema:\n{schema_json}"
    )


def plan_prompt(skill: LenderSkill | None = None) -> str:
    """Prompt to extract structured facts from an approved architectural plan."""
    return (
        "You are an expert civil engineer and blueprint examiner. "
        "Read this approved building plan drawing or document. "
        "Extract the facts into JSON matching the PlanFacts schema:\n"
        "- floors_approved (number of approved floors, ground floor counts as 1)\n"
        "- footprint_shape (short description, e.g. 'rectangle, 30 by 40 ft')\n"
        "- approx_built_up_sqft (approximate built-up area per floor in square feet, if stated)\n"
        "- front_openings (number of doors and windows visible on front elevation, if shown)\n"
        "- rooms (list of rooms named on the ground floor plan)\n"
        "- notes (anything a site inspector should check against in one or two sentences)"
    )


def copilot_prompt(case: Case, visits: Sequence[Visit] | None = None) -> str:
    """System prompt for Nirmaan Copilot with loan context."""
    case_summary = (
        f"Loan Reference: {case.loan_ref}\n"
        f"Borrower: {case.borrower_name}\n"
        f"Address: {case.address}\n"
        f"Current Stage: {case.current_stage or 'None'}\n"
        f"Sanctioned Amount: INR {case.sanctioned_amount or 'N/A'}\n"
    )
    return (
        f"You are Nirmaan Copilot, an AI assistant for housing finance loan officers and site inspection engineers.\n"
        f"Case Context:\n{case_summary}\n"
        f"You have access to tools to query visits, stages, audit events, and lender rules.\n"
        f"Answer queries accurately, concisely, and professionally."
    )
