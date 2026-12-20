# Submission note — Team Anatha, Dark Factory Hackathon (Exposure)

This repository publishes the submission-package exactly as exported from the BAND room run.

Honest limits: stages were built in place and only the final cumulative stage-4 tree was exported.
Stage-1..3 folders were not reconstructed or backfilled; their hashes and verdicts live in room.json.
The video is an evidence deck from the real room log, not a screen recording.

Cost: $0 paid. GitHub Copilot Free seats, BAND free tier, no paid APIs.
See FACTORY.md (manual spend report) and usage.json (harness usage; Copilot seats are not captured by the harness).

Video: https://youtu.be/7jNqVSlQk50

## Verification addendum — 21 Dec 2026, 03:58 WIB (before the 22 Dec 00:00 WIB edit deadline)

Fresh checks run against this exact package; nothing was backfilled and
the honest limits above are unchanged.

- Public clean-container proof in this repository: GitHub Actions run
  50590461976, completed/success on 20 Dec 2026 — steps "Build stage-4
  image" and "Run clean container no network, health check via exec"
  both passed. (Correction: FACTORY.md/PRESENTATION.md previously cited
  run 50588881867, a pre-publication proof that is not in this
  repository's Actions; the citation now points at the public run a
  judge can open.)
- Local factory tests: `python3 -m unittest discover -s tests` → 17/17 OK.
- Mandate lint: `mandate_lint.py --strict mandates` → passed, 0 warnings.
- Package check: `repo_check.py` → passed, with warnings that stage-1/,
  stage-2/ and stage-3/ are absent (the disclosed limit above) and that
  room.json must be read fully before committing.
- room.json recount: 2,049 messages (882 tool_call + 882 tool_result,
  163 thought, 119 text, 3 participant); senders Express Lead 666,
  Express Author 917, Express Reviewer 458, human (Anatha Gaming) 8 —
  matching FACTORY.md. Room 84af3e49-d9a1-46c9-ae4f-28ee4a83c908,
  exported 2026-12-20T06:00:15Z, scope full.
- Hashes re-verified: stage-4/main.py 107,689 bytes SHA-256
  4e55bd1b176386a4753f9dad1862ab5ffedb0a134fa2016138b81ca5f2203643;
  Dockerfile 141 bytes 8839c23c…; RUN.md 215 bytes b5924d7e… — identical
  to the values recorded at export. Every file in this repository also
  matches the exported local package blob-for-blob.
- Not claimed: the official harness check was not re-run in this pass
  (the local environment lacks its httpx dependency), so no harness
  pass is asserted here.

## Second pass — 21 Dec 2026, before the edit deadline
Documentation-only corrections; no stage code, mandate, room.json, or
usage.json byte changed, and nothing was backfilled.
- FACTORY.md: two pre-submit template placeholders ("to be completed /
  to be filled") replaced with the measured-run record already in the
  same file (rejections R1–R4/R1–R3/R1/R1+R2; stage times
  12:03→12:14, 12:16→12:25, 12:26→12:35, 12:36→12:54 WIB).
- PRESENTATION.md: stale "harness check still to run before submit"
  replaced with the same not-claimed disclosure as above.
- README.md: harness command clarified as run from a challenge-repo
  checkout; the harness is not vendored in this repository.
- Re-verified this pass: local factory tests 17/17 OK; stage-4
  main.py/Dockerfile/RUN.md hashes identical to the values above.
