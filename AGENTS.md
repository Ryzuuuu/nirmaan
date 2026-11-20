# Working rules for every agent in this workspace

You are building Nirmaan, AI site verification for Indian home loans, at the Startup Buildathon.
The specification lives in the skills under `.agents/skills/`. The order of work lives in `BUILD_PLAN.md`.

## Work autonomously

- Do not ask for permission or confirmation for normal work: creating files, editing code, installing Python
  packages into the project virtual environment, running the app, running tests, and fixing failures.
- When something is unclear, pick the option the skills describe, note the assumption in BUILD_PLAN.md, and keep going.
- Only stop and ask the user for: signing in to an account, entering or creating any API key or secret, spending money,
  deleting anything outside this folder, or a decision the skills do not cover and that cannot be undone.
- Never tell the user to do a step you can do yourself with the terminal or the browser.

## How to work through a phase

1. Read BUILD_PLAN.md and pick the first unchecked phase.
2. Load the skills that phase names and follow them exactly, including model IDs, API versions and fixes listed there.
3. Build it, then run the tests and the app. Use the built in browser to click through pages you changed.
4. If anything fails, read the error, fix it, and run again, up to five attempts before reporting what is blocking.
5. Tick the phase in BUILD_PLAN.md, write one line on what was verified, then continue with the next phase
   unless the user asked for only one.

## Save tokens, the quota is small

- Load only the skills the current phase names. Do not reread a skill or file already read in this conversation.
- Read files in parts (search first, then open the lines you need), never whole large files when a few lines will do.
- Edit files with small targeted changes. Do not rewrite a whole file to change a few lines.
- Run tests quietly (`pytest -q`) and show only the failing part of any long output.
- Use the browser and screenshots only to verify a page you changed, not to explore.
- Keep replies short: what changed, what was verified, what is next. No restating the plan or the code.
- Do not generate example data, long comments or documentation nobody asked for.
- If the same fix fails twice, stop guessing, read the exact error and the relevant skill section once, then fix.

## Scoring priorities

Judging weights: working product 30%, architecture and engineering quality 20%, Google AI depth 20%, problem fit 15%,
UX and accessibility 10%, innovation 5%. So: a fully working core beats extra features, keep code clean and tested,
give every Google model a real job, and make every screen usable and accessible. If time is short, cut features,
never cut working end to end flow or tests.

## Accuracy first

- Optimise in this order: zero wrong releases, every fake caught, correct stage, then speed and tokens.
- Follow the nirmaan-accuracy skill for every prompt, model or threshold decision.
- Every number shown to judges must come from a measurement in this workspace. Never invent or round up.

## Hard rules

- Never print, log or paste API keys. Read them from `.env` or Secret Manager.
- Keep the release decision in plain code (`app/decision.py`), never inside a prompt.
- Escape all model text before putting it in HTML.
- Never say a feature works without running it. Report honestly what was and was not tested.
- Judge facing text (pitch, slides, form answers) uses no dashes and no semicolons.
