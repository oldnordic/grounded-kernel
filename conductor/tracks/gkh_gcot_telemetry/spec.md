# Track Specification: GKH GCOT Telemetry + Doom-Loop Escalation

## 1. Overview
Evidence from the gkh-rust phase-1 run-2 campaign (2026-08-26): a generation entered a read/recall doom loop (40 turns, 13 compactions, ~19 ineffective patch attempts, 0 landed changes) and **no GCOT detector fired** — the pipeline log contains zero intervention records. We currently cannot answer: did a detector trigger? If it did, was the steer ignored? This track adds GCOT trigger telemetry with post-steer outcome tracking, escalates the doom-loop response from advice to law, and fixes per-origin recall-empty accounting (proper fix for the clamped -50% display bug).

## 2. Functional Requirements

### FR1: GCOT Trigger Telemetry (`detectors.py`, `driver.py`, `events.py`, `evolution/learning_log.py`)
- New `GCOTInterventionEvent`: detector name, turn, matched pattern (truncated), steer text injected (truncated), campaign/generation context.
- Emitted on EVERY detector that fires (all 12 detectors incl. post_compaction_amnesia) and on the harness commit-mandate (driver.py:743-749).
- Persisted per generation: `gcot_interventions` JSON column (migration-safe) listing {detector, turn, pattern}.
- Transcript marker records ({type: "gcot_intervention", ...}) in the per-generation JSONL so trigger points are greppable in transcripts.

### FR2: Post-Steer Outcome Tracking (`driver.py`, `supervisor.py`)
- After an intervention fires, watch the next 3 turns: did the steered-against behavior STOP? (e.g. for read-hesitation: no further k.read of already-read paths; for commit mandate: a k.patch follows).
- Record per intervention: `outcome: effective | ignored | exhausted` (exhausted = budget ended before 3 turns).
- Efficiency receipt gains a GCOT section: interventions per detector, effective/ignored rates, and per-generation intervention counts.

### FR3: Doom-Loop Escalation — Law, Not Advice (`driver.py`)
- Track per-generation `read_counts: dict[path, int]` (already partially exists via read_paths_prior — extend with counts).
- Stage 1 (current): soft steer on repeat detection.
- Stage 2 (new): after the SAME path is read ≥3 times in one generation, `k.read` of that path returns a REFUSAL payload: `{"available": false, "reason": "already read N times this generation — use the content you have (turn X)", "refusal": true}` — the harness refuses, the model cannot re-read.
- Stage 3 (new): after ≥2 ignored steers of any kind in one generation, inject a hard directive: STOP investigating, produce the best patch possible with current knowledge, or declare INCONCLUSIVE. (An honest INCONCLUSIVE is a valid episode outcome; a doom loop is not.)

### FR4: Per-Origin Recall-Empty Accounting (`supervisor.py`, `learning_log.py`, `efficiency.py`)
- Count empty recalls separately for origin=driver vs origin=model (migration-safe columns).
- Replace the clamped `auto_recall_injection_rate` formula (efficiency.py:277) with the proper per-origin computation; remove the clamp note.

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs/placeholders; refusal payloads must be honest and include the turn where the content was first read.
- **Fail-First TDD:** `tests/test_gcot_telemetry.py` first: intervention event emission per detector, outcome classification (effective/ignored/exhausted), stage-2 refusal on 3rd read of same path, stage-3 directive after 2 ignored steers, per-origin empty accounting, receipt GCOT section.
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite green (currently 378).
- **Out of scope:** changing detector patterns themselves, changing compaction policy, LLM prompt restructuring beyond the stage-3 directive.
