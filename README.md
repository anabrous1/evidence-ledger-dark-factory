# Evidence Ledger Factory — Dark Factory submission (Exposure)

Team Anatha (solo entrant), Dark Factory hackathon, Exposure track.
A 3-seat dark factory in BAND Desktop — express-lead plans,
express-author builds, express-reviewer independently checks — that
builds the Exposure service stage by stage with no human steering after
each stage dispatch. See FACTORY.md for seats, design choices, failures,
cost, and time, and SUBMISSION-NOTE.md for honest limits and the
21 Dec 2026 verification addendum.

## Layout
- `mandates/` — generic seat mandates, file name = seat name, each
  starting with Harness/Model lines.
- `room.json` — full BAND session export, unedited (2,049 messages;
  read fully before committing — exports are not auto-redacted).
- `usage.json` — Copilot seats are reported manually in FACTORY.md per
  the participant guide (the harness usage command reads Claude Code
  and Codex session logs only).
- `stage-4/` — the final cumulative service as exported from the room:
  Dockerfile, RUN.md, source (main.py 107,689 bytes, SHA-256
  4e55bd1b176386a4753f9dad1862ab5ffedb0a134fa2016138b81ca5f2203643).

## Honest limits (unchanged)
Stages were built in place in one workspace, so only the final
cumulative stage-4 tree was exported. Stage-1..3 folders were not
reconstructed or backfilled after the fact; their acceptance evidence
(hashes, reviewer findings, verdicts) lives in room.json and is
summarised in FACTORY.md. Hand-written stage code never entered this
package: the stage code came out of the BAND room collaboration.

## Verify
```
# clean container, no outbound network: see stage-4/RUN.md
docker build -t exposure stage-4
docker run --rm -p 8080:8080 -e PORT=8080 exposure
# then GET http://localhost:8080/health -> {"status":"ok"}
# (the CI proof below ran the same image with --network none and
#  checked /health via docker exec, no outbound network)
# Official harness check runs from a challenge-repo checkout against
# this package (the harness itself is not vendored in this repo):
#   python -m harness check <this-package> --track exposure
```
Public clean-container proof in this repository's Actions:
run 50590461976 (20 Dec 2026, success — "Build stage-4 image" and
"Run clean container no network, health check via exec" both passed).
