# Implementation Plan: Unconfigured-Env Fallback, Guided-Path Truncation & Read-Memory Fix

**Track ID:** `gkh_unconfigured_env_and_guided_truncation_fix`
**Status:** `NEW`

---

## Phase 1: Unconfigured-Env Fallback (fix #1 — P0, live test failures)
- [ ] Task: Read `kernel.py:1503`, `:1549`, and the `adversarial_review` call
      site (~`:2400`) to get the exact literal error string the guidance
      branches gate on.
- [ ] Task: `llm.py:168-170` (`complete()`) — remove hardcoded fallback
      values for `GKH_LLM_BASE_URL`/`GKH_LLM_API_KEY`/`GKH_LLM_MODEL`,
      return the matching unconfigured-error result when any are
      missing/empty.
- [ ] Task: Apply the identical fix to `guided_complete()` — grep for its
      own env-var read site first (may or may not share the same lines).
- [ ] Task: Run `tests/test_kernel.py::test_serve_unconfigured_env`,
      `::test_guided_serve_unconfigured_env`,
      `::test_adversarial_review_unconfigured_env` — confirm all 3 now
      PASS.
- [ ] Task: Full `.venv/bin/python -m unittest discover -s tests` — confirm
      no new regressions vs the 642-test baseline (3 fewer failures, same
      or better pass count elsewhere).
- [ ] Task: Phase 1 Verification & Checkpoint.

## Phase 2: Guided-Path Truncation / finish_reason (fix #2 — P0, flagship-path bug)
- [ ] Task: Grep every real call site of `guided_complete(` before
      changing its return shape.
- [ ] Task: Add `finish_reason` (or equivalent) to `guided_complete()`'s
      return value — match `LLMResult`'s existing shape/access pattern
      (`llm.py:18-40`) rather than inventing a new convention.
- [ ] Task: `driver.py`'s `if guided:` branch (`:1076-1100`) — apply the
      same budget-growth-on-truncation + "you were truncated" notice logic
      as the `else:` branch (`:1101-1132`), same trigger condition.
- [ ] Task: `spawn_worker.py:35-39` — check existing `k.spawn`
      tests/usages, then pass an explicit, correct `guided=` argument
      (don't silently flip behavior without checking).
- [ ] Task: Re-check `docs/audits/2026-08-31-self-audit.md` finding #1
      (bare-tuple vs `LLMResult` asymmetry) — confirm it's resolved as a
      natural consequence, not left half-fixed.
- [ ] Task: Real test: force a truncated guided completion (small
      `max_tokens`, long expected reasoning) and confirm the budget grows
      + notice appears, matching the non-guided path's already-tested
      behavior — find or write the equivalent test to the existing
      non-guided truncation-growth test.
- [ ] Task: Phase 2 Verification & Checkpoint.

## Phase 3: Proactive Read-Memory Card (fix #3 — real campaign reproduction)
- [ ] Task: Locate exactly where each turn's prompt is assembled in
      `driver.py` (the same place `MechanicalTaskLedger.render_status_card()`
      output gets inserted, for consistency).
- [ ] Task: Add a compact "already inspected" status card sourced from
      `kernel.py`'s existing `self._read_counts`/`self._read_first_turn`
      dict — render only when non-trivial already-read state exists (avoid
      cost on the common no-re-read case).
- [ ] Task: Wire it to appear starting at the 2nd hit on a given
      `(file, bucket)` span, ahead of the existing 3rd-hit hard refusal in
      `kernel.py:514-536` (which stays as-is, unchanged, as the backstop).
- [ ] Task: Real regression test — construct a scripted turn sequence that
      re-reads the same file span twice, assert the proactive card appears
      on turn 2 (before the hard refusal would fire on turn 3).
- [ ] Task: Re-run (or construct a scaled-down repro of) the
      `phase2d2_registry_dispatch`-style scenario if feasible within CI
      time budget — confirm fewer redundant `k.read` calls before the
      first `k.patch` than the original `gkh-rust-queue-d2-r2.log`
      reproduction (24 turns spent before first patch) — document the
      before/after turn count even if a full live-model re-run isn't
      practical for CI; a scripted/mocked-model version of the same driver
      loop path is acceptable if it exercises the real card-rendering code.
- [ ] Task: Phase 3 Verification & Checkpoint.

## Phase 4: Regression Gate
- [ ] Task: Full `.venv/bin/python -m unittest discover -s tests` — final
      real count and pass/fail, pasted verbatim (no `tail`-truncated runs
      — the investigation agent's own report flagged this exact mistake
      once already this session).
- [ ] Task: Confirm no `GKH_LLM_BASE_URL`/`GKH_LLM_API_KEY`/`GKH_LLM_MODEL`
      literal defaults remain anywhere in `llm.py` via
      `grep -n "192.168.1.206\|sk-strix-35b" src/grounded_kernel/llm.py`
      — must return zero matches.
- [ ] Task: Final Phase Checkpoint & QA Receipt generation (this repo's
      own `qa_receipt_*.md` convention, matching the format already seen
      in `qa_receipt_track_phase2d2_registry_dispatch.md`).
