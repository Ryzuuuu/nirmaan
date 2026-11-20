---
name: nirmaan-accuracy
description: How to make Nirmaan's verdicts as accurate and reliable as possible and how to measure accuracy honestly on labelled footage, including the evaluation script, metrics, threshold calibration and writing measured numbers into the pitch. Load when tuning prompts, models or thresholds, when building scripts/evaluate.py, or when asked for accuracy numbers.
---

# Maximum accuracy, measured honestly

## The goal, in order of importance

1. **Zero wrong releases.** Releasing money for a stage that is not built is the only unforgivable error.
2. **Every fake caught.** A missed fake is expensive, a false alarm only costs an engineer a minute.
3. **Correct stage** as often as possible.
4. Speed and token cost, only after the first three.

## Techniques that raise accuracy (use all of them)

- **Strongest model for the judge**: Gemini 4 Argon on Vertex AI. Fall back only when it is unavailable, and record it.
- **Second opinion** from Gemini 4 Carbon when confidence is between 0.55 and 0.85. On disagreement keep the more
  cautious (lower) stage and send to an engineer.
- **Separate sceptic call** so one model does not argue itself into both answers. Low resolution video plus 4 full
  resolution stills (pixel grids and moire vanish at low resolution).
- **Structured output with a schema** for every judgement. Never parse free text.
- **Temperature** 0.2 for the judge, 0.0 for the sceptic and plan reading.
- **Evidence with timestamps** is required for every element the judge relies on. No evidence, no stage.
- **Whole footprint rule**: a stage counts only if it is visible across the whole footprint, not one corner.
- **Challenge code on paper**, read by both judge and sceptic, never guessed. A code on a screen is a fraud signal.
- **Embeddings over 6 keyframes** with best match averaging, so different camera paths still match the same house.
- **Gemma pre-check** as an independent cheap opinion, advisory only.
- **Learning loop**: the latest engineer corrections go into the judge prompt.
- **Fix the rubric, not the code**: when the judge confuses two stages, sharpen the stage descriptions in
  `skills/lender-default/stages.yaml`.
- **The decision is plain code**, so its behaviour is exact and testable.

## Measuring: scripts/evaluate.py

Footage folder with `labels.csv`: `file,true_stage,is_fake,required_stage,code`. For each row, create a loan and a
visit as a later visit (anchor set, recorded on the plot) and run the real pipeline. Record: model_stage, confidence,
fake flag, outcome, should_release (`not is_fake and true_stage >= required_stage`), seconds, tokens, models used.

Report exactly these, nothing invented:
- **Stage accuracy**: model_stage equals true_stage, out of all real videos
- **Fakes caught**: fake videos not released and flagged, out of all fakes
- **Wrong releases**: released when should_release is false. **Must be 0.**
- **Correct automatic releases**, median seconds upload to verdict, average tokens per check

## Calibrating the threshold

If wrong releases are above 0, raise `release_confidence` in `stages.yaml` in steps of 0.05 and rerun, until wrong
releases are 0. Report the threshold used and how many correct releases it still allows. Never lower it below 0.85.

## Writing numbers into the pitch

Replace the ★ in `D:\Buildathon\buildathon-kit\4-demo-script.md` with measured values only, and add a row to its
"Measured facts" table with the date and the number of videos. With fewer than 5 real videos, say "on our first N
real houses" so the sample size is honest. Never round up, never estimate, never fill a ★ without a measurement.
