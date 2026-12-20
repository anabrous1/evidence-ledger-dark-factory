# Evidence Ledger Factory — Dark Factory (Exposure)
Team Anatha · 3 seats GitHub Copilot/Auto · stages 4/4 accepted ·
room 20 Dec 2026 11:58–12:58 WIB · model spend $0 ≈ Rp0
## Bet
The factory is the product: lead plans, author builds, reviewer
rejects. Errors are caught by the seat whose job is to reject.
## Results (measured, room.json)
| Stage | Dispatch→checkpoint WIB | Reviewer findings | Verdict |
|---|---|---|---|
|1|12:03→12:14|R1–R4 invalid import, 404 idempotency, token field|repaired, agreed|
|2|12:16→12:25|R1–R3 Heron .post/.dev, Crane tilde, rc order|repaired, agreed|
|3|12:26→12:35|R1 minimum-set batch empty|repaired, agreed|
|4|12:36→12:54|R1 known/as_of, R2 late-scan knowledge|repaired, agreed|
Final main.py 107,689 B sha256 4e55bd1b…3643. Clean container:
Actions run 50590461976 (public repo), --network none, /health ok.
## Teamwork evidence
2,049 room messages; 10 blocking findings, each with smallest
reproduction, repair revision, Docker retest, explicit agreement.
Human: 8 messages (roster, capability, 4 dispatches, checkpoint,
export) — zero in-stage steering.
## Honest limits
Stages built in place; only final cumulative tree exported, so
stage-1..3 folders are not reconstructed — their hashes/verdicts
live in room.json. Video is an evidence deck from the real room
log, not a screen recording. The official harness check was not
re-run in the 21 Dec verification pass, so no harness pass is
claimed (see SUBMISSION-NOTE.md addendum).
## Reproduce
stage-4/RUN.md: docker build -t exposure . && docker run --rm
-p 8080:8080 -e PORT=8080 -v exposure-data:/data exposure
