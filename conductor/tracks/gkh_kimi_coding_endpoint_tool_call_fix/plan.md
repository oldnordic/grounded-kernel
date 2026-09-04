# Plan

## Phase 1: Investigation + Fix

- [x] Task: Read `src/grounded_kernel/llm.py`'s real `complete()` request-
      building code in full (real, exact current request body sent to
      `/chat/completions` -- headers, JSON keys, what happens when
      `tools=None`: is the `tools` key omitted entirely, or sent as
      `null`, or `[]`? Real, exact behavior, don't assume).
- [x] Task: Real, direct API investigation -- construct a real, minimal
      curl request (using the real, working key at
      `~/.config/gkh/kimi-k3.env`) matching exactly what `complete()`
      currently sends, reproduce the real tool-call-hallucination 400
      error. Then, systematically vary the real request (try explicit
      `"tools": []` instead of omitting the key entirely; try adding a
      real system-prompt instruction telling the model not to use tools;
      check Kimi's own real API docs, if reachable, for any
      coding-endpoint-specific parameter to disable built-in/platform
      tools) until a real, minimal, working request shape is found.
- [x] Task: Once a real, working request shape is confirmed via direct
      curl, apply the minimal real fix to `complete()` in llm.py to send
      that exact shape (only when hitting this specific endpoint, if the
      fix is endpoint-specific, or universally if it's a real, safe
      general improvement -- state which and why).
- [x] Task: Real, end-to-end verification: run the two existing real
      regression tests in `tests/test_reviewer.py`
      (`test_real_regression_known_bad_llama_rs_51f5f9ab`,
      `test_real_regression_known_good_phase_4_verification`) with real
      credentials sourced from `~/.config/gkh/kimi-k3.env` and
      `GKH_LLM_REVIEWER_MODEL=k3` (or whatever the real per-phase routing
      convention from commit d94dea3786 expects) -- confirm BOTH real
      tests pass against the real, live Kimi K3 endpoint (not the
      honest-fallback branch this time -- the real LLM path). This closes
      a real, standing gap from earlier tonight (the reviewer's real
      semantic judgment was never actually exercised end-to-end).
- [x] Task: Real, full test suite pass (this repo's own real pre-commit
      gate, budget ~5-6 real minutes).
- [x] Task: Update `conductor/tracks/gkh_per_phase_llm_routing/plan.md`
      or a new real note documenting the working Kimi K3 endpoint
      configuration for future reference (real base_url, real model
      name, the real fix applied) -- do not commit the actual API key
      anywhere in the repo.

Constraints: real work only, no fabricated request/response bodies --
every claim about what works or doesn't must come from an actual real
curl/API call you made. Do NOT write COMPLETED anywhere. Do not touch git
history destructively. Commit real, working, tested code and push to
origin when genuinely done.
