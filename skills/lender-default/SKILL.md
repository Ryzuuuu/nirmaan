---
name: lender-default
description: Construction stage verification rules for a self built RCC frame house in India. Load when judging a borrower walkaround video, guiding a capture, or deciding whether to release a home loan instalment for a lender that has not supplied its own schedule.
---

# Default lender skill

This skill tells Nirmaan how one lender wants construction verified. It is the demo default. A real
lender gets its own copy of this folder with its own stage names, payout percentages and thresholds.

## Files

- `stages.yaml` holds the stage list, the payout schedule, the decision policy, and extra notes for
  the judge and the voice guide. The service reads it at run time.

## How the stages are used

1. The voice guide makes sure every view in `policy.required_views` is captured.
2. The judge names the highest stage whose proof is visible across the whole footprint.
3. The decision engine releases an instalment only when the judged stage reaches the stage the
   instalment needs, confidence is at least `policy.release_confidence`, the capture is genuine,
   the challenge code matches, and the house matches the anchor visit.
4. Everything else goes to a human engineer. The first visit on a loan always does, because it
   becomes the anchor every later visit is compared with.

## Limits to state plainly

A video cannot show concrete strength, bar sizes, foundation depth, or whether the building
matches the approved plan. Never decide on those. Record visible concerns as advisory notes.
