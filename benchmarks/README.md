# Benchmark, 21 November 2026

`python scripts/benchmark.py 5 out.jsonl` copies stored visits into fresh loans owned by the lender `benchmark`
(never shown on the demo dashboard) and runs the full production pipeline on each, five times. Webhooks and the
BigQuery stream are off during the run. Raw results: `2026-11-21_runs.jsonl`.

| Video | Runs | Stage every run | Flagged not genuine | Today's code |
|---|---|---|---|---|
| Genuine walkaround, university hall (S6) | 5 | S6 5 of 5, confidence 0.95 every time | 0 of 5 | verified 5 of 5 |
| Genuine walkaround, lived in home (asked S5) | 5 | S6 5 of 5 | 0 of 5 | verified 5 of 5 |
| Fake, laptop screen | 5 | S0 5 of 5 | 5 of 5 | n/a |
| Fake, 2D cartoon | 5 | S3 4, S4 1 | 5 of 5 | failed 5 of 5 |
| Fake, replay showing 417 against today's 649 | 5 | S6 5 of 5 | 5 of 5 | failed 5 of 5 |

- 15 of 15 fake runs flagged. 10 of 10 genuine runs gave the same stage. No run released money.
- Upload to decision: median 61.6 s, range 18 to 228 s, two checks at a time from a laptop, with Gemma 503 cooldowns
  during the run. One run hit a Nano Banana timeout in the evidence step after the decision was already saved.
- Every first visit on a loan goes to an engineer by rule, so "review" is the expected outcome for all 25.
