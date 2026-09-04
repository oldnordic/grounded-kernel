# Plan

## Phase 1: Investigation + Implementation

- [x] Task: Read `src/grounded_kernel/pipeline.py`'s real DIRECTOR ->
      INVESTIGATOR -> MUTATOR -> QA phase sequence in full. For each real
      phase, determine whether it makes its own real LLM call (via
      `complete()`/`guided_complete()`/`run_agent_loop()`) and cite the
      real file:line. Decide, per phase, whether it belongs on the
      volume/local side or the reasoning/frontier side — real reasoning
      required, not assumed.
- [x] Task: Check for any existing real per-subsystem config convention
      elsewhere in this codebase (e.g. how `GKH_LLM_TIMEOUT`/
      `GKH_LLM_MAX_TOKENS` etc. are scoped, or any other subsystem with
      multiple named configs) before inventing new env-var naming — follow
      the real, established pattern if one exists.
- [x] Task: Add real, explicit `base_url`/`api_key`/`model` override
      parameters to `complete()` in `src/grounded_kernel/llm.py`, falling
      back to the existing global env-var reads when not passed. Real,
      minimal, backward-compatible change — do not alter existing
      behavior for any caller that doesn't pass the new params.
- [x] Task: Wire real phase-specific env-var resolution at each real call
      site identified in the first task — mutator's `run_agent_loop`
      (`driver.py`, called from `supervisor.py:748`) reads
      `GKH_LLM_MUTATOR_*` (fallback to global `GKH_LLM_*`); the reviewer
      gate's `review_candidate_artifacts()` (`reviewer.py`) reads
      `GKH_LLM_REVIEWER_*` (fallback to global) and actually USES the
      resolved model/base_url/api_key when calling `complete()` (currently
      its `model` kwarg is real but unused — wire it for real). Any other
      phase identified as needing routing in the first task gets the same
      treatment.
- [x] Task: Real, new unit tests: (a) confirm a phase-specific env var
      override actually reaches `complete()`'s real HTTP call (mock
      `complete()`/`requests`, assert the resolved base_url/model matches
      the phase-specific value, not the global one); (b) confirm omitting
      phase-specific vars falls back to the existing global vars
      unchanged (real backward-compatibility regression test); (c) confirm
      the reviewer gate's `model` kwarg is genuinely wired now (not dead)
      — a real test asserting `review_candidate_artifacts(model="x")`
      results in `complete()` receiving that model, not the global env
      value, when both are set differently.
- [x] Task: Update this repo's own real documentation (find where
      `GKH_LLM_*` env vars are documented today, if anywhere — README,
      CONFIG.md-equivalent, or code comments in `llm.py` — add the new
      per-phase vars there, matching the existing documentation style).

### Working Kimi K3 Endpoint Configuration (Verified Live)
For live evaluation / reviewer gate against Kimi's coding endpoint:
- `GKH_LLM_REVIEWER_BASE_URL="https://api.kimi.com/coding/v1"`
- `GKH_LLM_REVIEWER_MODEL="k3"` (or `kimi-for-coding/k3`)
- `GKH_LLM_REVIEWER_API_KEY="<api-key>"`
- Requirement: The Kimi coding endpoint rejects requests with `temperature != 1` (`{"error":{"message":"invalid temperature: only 1 is allowed for this model"}}`). `complete()` automatically adapts temperature to 1.0 when targeting `kimi.com/coding` or model `k3`.

Real verify commands: `.venv/bin/python -m pytest tests/test_llm.py
tests/test_reviewer.py -q` for the targeted areas, then the full suite
`.venv/bin/python -m unittest discover -s tests` before committing (budget
the real ~5-6 minute pre-commit gate run, same as every commit tonight).

Constraints: real work only, no fabricated env-var names invented without
checking for an existing convention first, no stub/dead parameters (the
whole point is making the reviewer's existing dead `model` kwarg real).
Do NOT write COMPLETED anywhere — leave the track at NEW. Do not touch
git history destructively. Commit real, working, tested code when
genuinely done and push to origin (sandbox may block push, as it has
every phase tonight — if so, commit locally and say so plainly).
