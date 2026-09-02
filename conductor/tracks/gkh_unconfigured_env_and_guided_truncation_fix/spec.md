# Track Specification: Unconfigured-Env Fallback, Guided-Path Truncation & Read-Memory Fix

**Track ID:** `gkh_unconfigured_env_and_guided_truncation_fix`
**Type:** Bug Fix
**Target Repository:** `grounded-kernel`
**Research Source:** User-directed, 2026-09-02 session. Consolidates:
  a general-purpose investigation agent's GKH gap audit (642 real tests run,
  3 live failures reproduced), an independent security-review hook flag on
  `llm.py`, and direct log analysis of a real `gkh-rust` evolutionary
  campaign (`gkh-rust-queue-d2-r2.log`, QA receipt
  `qa_receipt_track_phase2d2_registry_dispatch.md`) showing a real-world
  read-thrashing failure mode.

All three findings below were independently verified against source
(file:line cited) and, where applicable, reproduced via a real test run or
a real campaign log — not inferred from documentation.

---

## 1. Overview & Objective

Three related, currently-live defects in the LLM-completion and driver-loop
path:

1. **Hardcoded fallback secrets/endpoint mask the "unconfigured" error
   path.** `src/grounded_kernel/llm.py:168-170` defaults
   `GKH_LLM_BASE_URL`/`GKH_LLM_API_KEY`/`GKH_LLM_MODEL` to Luiz's personal
   LAN endpoint, a placeholder API key, and a local model path instead of
   failing closed. `kernel.py:1503`, `:1549`, and the `adversarial_review`
   call site (~`:2400`) all gate a helpful "Set GKH_LLM_BASE_URL,
   GKH_LLM_API_KEY, and GKH_LLM_MODEL" guidance message on an error string
   that these defaults make unreachable — the guidance branch is dead code.
   Reproduced live: `tests/test_kernel.py::test_serve_unconfigured_env`,
   `::test_guided_serve_unconfigured_env`,
   `::test_adversarial_review_unconfigured_env` all **FAIL** on current
   `HEAD` (confirmed via `.venv/bin/python -m unittest discover -s tests`,
   642 tests run, exactly these 3 failures, both an initial run and a
   follow-up `pytest -k "not live"` partial run agree).

2. **`guided=True` — the evolutionary engine's own production completion
   path (`evolution/supervisor.py:656`) — never sees `finish_reason`,
   so mid-generation truncation cannot trigger the 2026-08-28
   truncation-growth fix.** That fix (context-budget growth + a
   "you were truncated" notice on `finish_reason == "length"`) lives only
   in the driver's non-guided `else:` branch (`driver.py:1101-1132`). The
   `if guided:` branch (`driver.py:1076-1100`) has nothing to read, because
   `guided_complete()`'s return value (`llm.py:529-539`, a bare 4-tuple)
   carries no `finish_reason` slot at all — unlike `complete()`'s
   `LLMResult`, which supports both attribute and positional access
   (`llm.py:18-40`). Net effect: under `gkh evolve` (the harness's
   headline autonomous-coding mode), a mid-`<thought>` token-limit cutoff
   is silently fed back truncated with no budget increase and no notice —
   the same failure class the 2026-08-28 fix targeted, just missed in this
   path. `spawn_worker.py:35-39` compounds this: `k.spawn` subagents call
   `run_agent_loop` with no `guided=` argument, defaulting `False` —
   spawned subagents get zero GCOT steering at all.

3. **No proactive "you already saw this" signal before the reactive
   3-strike read guard fires — reproduced in a real campaign, twice.**
   `kernel.py:514-536`: `k.read()` tracks per-`(file, 50-line-bucket)` call
   counts (`self._read_counts`) and first-seen turn
   (`self._read_first_turn`), but only surfaces this state as a *refusal*
   on the 3rd hit — nothing in the turn-by-turn prompt tells the model
   proactively, on turn 1 or 2, "you already pulled this span, here is
   what you got." `MechanicalTaskLedger`
   (`src/grounded_kernel/context_graph.py:50`) does NOT fill this role —
   it is a coarse 3-phase task-completion tracker (inspect/patch/verify),
   marks "inspected" done on the *first* read of anything, and has no
   per-file state. Separately, `detect_post_compaction_amnesia`
   (`detectors.py:224`) and the `k.recall`/`k.recall_thread` cold-store
   system are real but gated on context compaction, which never triggered
   in the reproduction campaign below (ctx stayed at 23.1%, well under
   whatever threshold triggers compaction) — so that system is orthogonal
   to this bug, not a fix for it.
   **Reproduction**: `/mnt/Taciboss/scratch/agent/logs/gkh-rust-queue-d2-r2.log`,
   iteration 1: 25-turn budget (`GKH_MAX_TURNS` unset, fell to
   `local-override` default per `driver.py:907`), turns 0-23 spent almost
   entirely on repeated/overlapping `k.read` calls against
   `verb_registry.rs` and `events.rs`, `k.patch` only issued on the final
   turn (24/25), leaving zero turns to touch the second required target
   file (`verbs.rs`) or write the required TDD fail-first test. Iteration
   2 (same log, restarted from ROOT) reproduced the identical pattern,
   hitting the 3-strike refusal by turn 3. QA receipt confirms the
   resulting failure mode exactly:
   `qa_receipt_track_phase2d2_registry_dispatch.md` — FAIL, missing symbol
   `src/verbs.rs`, no new test file, 1 uncommitted path.

## 2. Requirements & Invariants

### 2a. Unconfigured-env fallback (fix #1)
1. `llm.py`'s `complete()` **and** `guided_complete()` must both read
   `GKH_LLM_BASE_URL`, `GKH_LLM_API_KEY`, `GKH_LLM_MODEL` from the
   environment with **no non-empty default** — missing/empty must produce
   the exact error string the `kernel.py` guidance branches already gate
   on (do not invent a new string; use `grep` to find the exact literal
   they check for at `kernel.py:1503`/`:1549`/`~:2400` and match it).
2. Return an honest `LLMResult`/error result (or raise, matching whichever
   existing convention `complete()` uses today) rather than attempting a
   network call to a hardcoded address.
3. Fix must apply symmetrically to both `complete()` and
   `guided_complete()` — this bug class (asymmetric handling between the
   two paths) is the same shape as fix #2 below; do not fix one and leave
   the other inconsistent again.
4. No new dependency, no config file — env-var-only, matching the existing
   pattern already used correctly by `cli.py:450-451` etc. for the
   health-check path.
5. All 3 currently-failing tests must pass; do not weaken or delete them.

### 2b. Guided-path truncation/finish_reason (fix #2)
1. `guided_complete()`'s return value must carry a `finish_reason` field
   (or equivalent) the driver can read — extend the return shape, update
   all real call sites (grep for `guided_complete(` before assuming you've
   found them all).
2. `driver.py`'s `if guided:` branch must apply the same
   budget-growth-on-truncation + "you were truncated" notice behavior as
   the `else:` branch (`driver.py:1101-1132`) — same trigger condition
   (`finish_reason == "length"`), not a reimplementation with different
   semantics.
3. `spawn_worker.py:35-39`'s `run_agent_loop` call must pass an explicit
   `guided=` argument matching the harness's actual intent for spawned
   subagents (confirm with the user or infer from how `k.spawn` is
   documented/used elsewhere — do not silently flip the default without
   checking whether some caller relies on `guided=False` today; grep for
   existing `k.spawn` usages/tests first).
4. Self-audit finding (`docs/audits/2026-08-31-self-audit.md` #1, the
   `LLMResult` vs bare-4-tuple asymmetry) should be resolved as a natural
   consequence of giving `guided_complete()` a proper structured return —
   do not leave a bare-tuple/attribute-access mismatch in place once
   touching this code.

### 2c. Proactive read-memory (fix #3)
1. Before the 3rd (blocking) hit on a `(file, bucket)` span, the model's
   turn prompt must be shown a compact "already inspected" summary sourced
   from the same tracking dict `kernel.py` already maintains
   (`self._read_counts`, `self._read_first_turn`) — reuse this state, do
   not build a parallel tracking structure.
2. Render style should match the existing
   `MechanicalTaskLedger.render_status_card()` convention
   (`context_graph.py`, short status-card text block) for consistency with
   what the model already expects to see each turn — do not invent an
   unrelated format.
3. This must fire proactively (e.g., starting on the 2nd hit, or anytime
   more than N already-seen spans exist) — not only as the existing
   post-hoc refusal on the 3rd hit. The existing 3-strike hard refusal
   stays as the backstop; this is an earlier, softer nudge layered in
   front of it.
4. Must not increase token cost materially for the common case (a task
   that never re-reads anything) — the card should only render when there
   is non-trivial already-read state to report, and should stay compact
   (span + turn-first-seen, not full content dumps).
5. Out of scope: the `k.recall`/`k.recall_thread`/post-compaction-amnesia
   system is a separate, already-working mechanism for a different trigger
   (context compaction) — do not conflate or modify it as part of this
   fix.

## 3. Non-Goals
- The evolution-gate near-100%-real-world-rejection finding (whole-file
  diffs instead of surgical patches inflating `complexity_delta`,
  `results.tsv` evidence) is a separate, larger investigation — not in
  scope here.
- The unverifiable "4-6.4x tokens vs opencode on SWE-bench" figure is not
  addressed by this track.
- `track-completion metadata.json` `IN_PROGRESS`-resume gap (`queue.py:253-350`)
  is a separate track candidate — not in scope here.
- Docs/test-count staleness (README/ARCHITECTURE/CHANGELOG disagreeing on
  test counts; `tracks.md` marking 2 tracks `COMPLETED` with no
  `metadata.json`) is a separate, low-risk cleanup — not in scope here.

## 4. Open Questions For Implementation
- Exact wording of the "unconfigured" error string `kernel.py` gates on —
  read it directly, do not guess.
- Whether `guided_complete()`'s return type change should be a new
  dataclass (matching `LLMResult`'s shape) or an added tuple element —
  implementer's call; prefer matching `LLMResult`'s existing shape for
  consistency per requirement 2b.4.
- Correct default for `spawn_worker.py`'s `guided=` argument — check for
  existing tests/usages asserting `k.spawn` behavior before deciding.
