# Evidence Ledger Factory — Dark Factory submission (Exposure)

Team Anatha (solo entrant), Dark Factory hackathon, Exposure track.
A 3-seat dark factory in BAND Desktop — express-lead plans,
express-author builds, express-reviewer independently checks — that
builds the Exposure service stage by stage with no human steering after
each stage dispatch. See FACTORY.md for seats, design choices, failures,
cost, and time.

## Layout
- `mandates/` — generic seat mandates, file name = seat name, each
  starting with Harness/Model lines.
- `room.json` — full BAND session export, unedited (read fully before
  committing; exports are not auto-redacted).
- `usage.json` — harness usage output; Copilot seats are reported
  manually in FACTORY.md per the participant guide.
- `stage-1/` .. `stage-4/` — complete service per stage: Dockerfile,
  RUN.md, source. Each stage folder is self-contained and holds that
  stage's solution, not a later one.

## Verify
```
python -m harness check . --track exposure
# stage-1 clean container, no outbound network: see stage-1/RUN.md
```

## Status honesty
This package folder is the packaging scaffold. It becomes the submission
only when the room-produced stage folders, room.json, and usage.json land
in it and harness check passes. Hand-written stage code never enters it:
a stage counts only if its code came out of the BAND room collaboration.
