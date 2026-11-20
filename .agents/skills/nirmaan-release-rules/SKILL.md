---
name: nirmaan-release-rules
description: The construction stages, the nine checks and the exact release, hold or engineer review rule Nirmaan uses, plus the prompts for the judge, sceptic, voice guide and borrower message. Load this when writing decision logic, stage definitions, prompts, or the lender rulebook file.
---

# Stages, checks and the release rule

## Stages (self built RCC frame house)

| Code | Name | Hindi | Proof on video | Demo payout |
|---|---|---|---|---|
| S0 | Plot only | केवल प्लॉट | Open land, no excavation | 0% |
| S1 | Foundation | नींव | Trenches or footing pits, starter bars rising | 15% |
| S2 | Plinth complete | प्लिंथ पूरा | Plinth beam round the whole footprint, ground raised | 15% |
| S3 | Walls to lintel | लिंटल तक दीवारें | Walls about door height, openings, lintel cast or shuttered | 20% |
| S4 | Roof slab cast | छत की ढलाई | Concrete slab over the floor, props may remain | 25% |
| S5 | Plastered and services in | प्लास्टर और फिटिंग | Plaster inside and out, conduits, no doors | 15% |
| S6 | Finished | घर तैयार | Flooring, doors, windows, paint | 10% |

Payouts are a demo default, not any real lender's policy. Store all of this in `skills/lender-default/stages.yaml`
with a `SKILL.md` next to it, and build the prompts from that file, so a new lender is a new folder, not new code.

Policy values: release_confidence 0.85, second opinion between 0.55 and 0.85, same_house_min_similarity 0.80,
duplicate_min_similarity 0.985, max_distance_m 150, require_challenge_code true, required views front, sides,
top, inside_ceiling, landmark, max_dark_ratio 0.5, max_blurry_ratio 0.6, first_visit_needs_engineer true,
stall_days 90, link_ignored_days 7.

## The release rule is plain code, never a prompt

Models only report evidence. A pure function decides, so the same evidence always gives the same answer and every
outcome has reasons a regulator can read. Checks, in order:

1. **Second opinion** (if taken): agree, then use the higher confidence. Disagree: fail, keep the more cautious stage
2. **Genuine capture**: fail if the sceptic says not genuine, with its first signal as the detail
3. **Today's code**: pass if the code appears in judge or sceptic output. Wrong code or missing: fail
4. **Coverage**: warn if any required view is missing
5. **Capture quality**: warn if more than 50% of frames are dark (mean grey under 45) or 60% blurry (Laplacian variance under 40)
6. **Same house**: warn on the first visit (no anchor). Fail below 0.80 similarity to the anchor. Warn if the anchor
   could not be compared. **Fresh footage**: fail at 0.985 or more similarity to any earlier visit (reused video)
7. **Gemma pre-check** (advisory): warn if Gemma says no real building or not a real photo
8. **Location**: fail beyond 150 m of the plot pin. Warn if there is no pin ("No plot pin on this loan") or the phone shared nothing
9. **Approved plan**: fail if more floors are visible than the plan allows
10. **Stage** against the requirement, and **Confidence** against 0.85

Outcome:
- Any fail other than Stage: **review** (engineer), reasons are the failed checks
- Stage below requirement with high confidence: **hold**, tell the borrower what is missing
- First visit on a loan: **review**, an engineer confirms the baseline and it becomes the anchor
- Stage reached, confidence high, no warnings: **release**
- Anything else: **review**

An engineer review always wins, is written to the audit trail, and becomes a Lesson for the judge prompt.

## Prompts (short versions, keep the rules)

**Voice guide** (system instruction): You are Nirmaan, a friendly site visit guide on a live video call with
{first_name}. Speak only {language}, warm, simple, one instruction at a time. Start at once: greet, say it takes two
minutes, say the code {code} slowly twice, ask them to write it on paper and hold it against a wall. Then guide
front, sides, top, inside looking at the ceiling, landmark. Ask to fix blurry, dark, too close or cut off views.
Only call mark_view after you have clearly seen the view in the camera frames. Never say whether the loan will be
approved, never judge construction quality. When done, thank them and call finish_capture.

**Judge**: construction stage inspector for an Indian housing finance lender. Use exactly the stage list. Judge only
what is clearly visible across the whole footprint. Timestamps MM:SS for each element. Read the handwritten code or
return null, never guess. Confidence must reflect real doubt. You cannot see inside concrete: never comment on
strength or safety, only advisory observations. Append the latest engineer Lessons for this lender.

**Sceptic**: fraud analyst. Is this a genuine live recording of a real building? Look for moire, pixel grids,
bezels, screen glare, no perspective change when the phone moves, editing jumps. Note if the code is shown on a
screen instead of paper. Be strict: a false alarm is cheap, a missed fake is expensive.

**Borrower message**: three kind sentences in their language. Release: congratulations, instalment on its way.
Hold: what is missing, record again when done. Review: an engineer will check within two working days, nothing is
wrong on your side. Never mention scores, fraud checks or codes.

**Gemma pre-check**: these frames are from a phone video of a house under construction. Reply with one JSON object:
building_visible, real_photo (false for drawings, renders, cartoons or a photo of a screen), framing_ok, note.
