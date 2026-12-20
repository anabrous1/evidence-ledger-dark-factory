# FACTORY.md — Evidence Ledger Factory (Dark Factory, Exposure track)

## Seats (exact room names, harness, model)
- express-lead — Harness: GitHub Copilot / Model: Auto — decomposition,
  sequencing, obligation register, evidence ledger. Does not implement.
- express-author — Harness: GitHub Copilot / Model: Auto — implementation,
  one scoped work item at a time, proof packet per handoff.
- express-reviewer — Harness: GitHub Copilot / Model: Auto — independent
  verification, isolated-environment rehearsal. Does not implement fixes.
Seats share harness+model, which the participant guide explicitly allows.
Mandate files are named after the seats and start with the Harness/Model
lines above; `mandate_lint.py --strict` passes with 0 warnings (verified
20 Dec 2026). Mandates are generic: no endpoint paths, field names, or
error codes from the track appear in them.

## Design choices and reasons
- Obligation register first: every normative obligation in the dispatched
  job gets an identifier, source, interpretation, proving evidence, and
  named ambiguity before any item starts. Nothing is built against an
  unregistered obligation, and no obligation is weakened to obtain a pass.
- One item at a time, smallest complete change, smallest runnable
  deliverable proven early in a fresh isolated environment with external
  connectivity disabled. Cached local state is not evidence.
- Proof packets, not summaries: each handoff carries commands run, raw
  results, committed revision and digest. The reviewer derives expected
  behaviour from the job text before reading the builder's summary, re-runs
  checks itself, and owns the clean-container rehearsal from documentation
  alone.
- Bounded recovery: a rejection must name the smallest reproduction and go
  to both builder and planner; at most 3 repairs per item, then the lead
  re-plans with a named decision. Accepted revisions are immutable; a
  repair that breaks accepted work is itself a rejection.
- Hands-off autonomy: after the single human dispatch per stage there is
  no steering, hint, approval, or rerun. Any human intervention is
  recorded in this file with time and content, never hidden.

## What failed / recovery from bad work
Recorded in "Measured run — 20 Dec 2026" below, from room.json only:
every stage was rejected at least once (stage 1: R1–R4; stage 2:
R1–R3; stage 3: R1; stage 4: R1 then R2), each rejection naming the
failure, the repair, the Docker retest, and the reviewer's explicit
agreement. No failure is claimed here that the room log does not show.

## Measured cost and time
- Model spend: seats run on the free BAND tier with GitHub Copilot Auto;
  spend reported as $0 ≈ Rp0 unless usage evidence shows otherwise.
- `usage.json`: the harness usage command reads Claude Code and Codex
  session logs only, so GitHub Copilot seats do not appear in it; per the
  participant guide their model, time, and spend are reported here instead.
  The generated usage.json is still committed as produced.
- Room time per stage (dispatch to accepted checkpoint, WIB, from
  room.json): stage 1 12:03→12:14 · stage 2 12:16→12:25 ·
  stage 3 12:26→12:35 · stage 4 12:36→12:54.

## Stand it up again
1. Install BAND Desktop, create three seats named express-lead,
   express-author, express-reviewer (GitHub Copilot / Auto).
2. Paste each seat's mandate from `mandates/` as its instructions.
3. Confirm roster: each seat addresses the other two by @handle and
   replies in both directions; confirm capability (files, shell,
   container, version control) before opening any work package.
4. Dispatch one job to @express-lead with the complete requirements text
   verbatim; then stay hands-off until the lead's checkpoint.
5. Export the room to `room.json`, generate `usage.json`, run
   `python -m harness check . --track exposure` before pushing.

## Measured run — 20 Dec 2026 (from room.json, WIB = UTC+7)
Room `84af3e49-d9a1-46c9-ae4f-28ee4a83c908`, 2,049 exported messages
(119 text, 1,764 tool call/result, 163 thought, 3 participant).
Human messages: 8 total — roster check 11:59, capability check 12:00,
one dispatch per stage (12:03 / 12:16 / 12:26 / 12:36), checkpoint
request 12:53, export request 12:58. No steering inside any stage.
- Stage 1: dispatch 12:03 → checkpoint 12:14 WIB. Reviewer rejected
  R1–R4 (invalid import accepted, 404 not cached as idempotency
  refusal, token extra-field, +1); author repaired; reviewer agreed
  resolved after Docker retest.
- Stage 2: dispatch 12:16 → checkpoint 12:25 WIB. Rejected R1–R3
  (Heron .post/.dev rejected, Crane tilde ordering reversed, Heron
  rc ordering); repaired; agreed. Final sha aabb3721…
- Stage 3: dispatch 12:26 → checkpoint 12:35 WIB. Rejected R1
  (simultaneous minimum-set fallback missing, 3-slot api/worker/libz
  returned empty plan); repaired; exact batch passed, 2-slot
  counterexample empty as required. Final sha 2dc05187…
- Stage 4: dispatch 12:36 → checkpoint 12:54 WIB. Rejected R1
  (known/as_of exploit reconstruction) then R2 (late-scan request-time
  knowledge); both repaired and retested (known24 false / known30
  true; known29 [] / known30 exposure opened16).
Final deliverable: stage-4/main.py 107,689 bytes, SHA-256
4e55bd1b176386a4753f9dad1862ab5ffedb0a134fa2016138b81ca5f2203643;
Dockerfile 141 bytes 8839c23c…; RUN.md 215 bytes b5924d7e….
Stages were built in place in one workspace, so only the final
cumulative tree was exported; stage 1–3 acceptance evidence (hashes,
findings, verdicts) is in room.json. This is stated honestly rather
than reconstructing stage folders after the fact.
Clean-container proof after export: GitHub Actions run 50590461976 in
this public repository (success, 20 Dec 2026), docker build + run
--network none + /health {"status":"ok"}. See the 21 Dec 2026
verification addendum in SUBMISSION-NOTE.md.
Model spend $0 (free BAND tier, Copilot Auto); room wall time
11:58–12:58 WIB.
