# Track: gkh_truncation_spiral — repeated max_tokens-cap turns burn the dose

**Status:** IMPLEMENTED 2026-09-02 (F1+F2 landed; F3 re-scoped to the DONE-gap
root cause found in the E5 trace — see below). Awaiting battery re-run gate.
**Owner:** kimi · **Evidence:** /mnt/Taciboss/scratch/agent/logs/gkh_battery_E{1,2}.log

## Finding

E1 (two dependent bug fixes) and E2 (compaction survival, GKH_CTX_BUDGET_TOKENS=6000)
both ended DOSE_EXCEEDED with the same signature:

- Consecutive turns with `out` tokens at exactly the cap: 2048 → 4096 → 8192 → 8192
  (the persisted max_tokens escalation, commit 142352a4a0, works — the model simply
  refills each new budget).
- LLM wall time per turn: 57s → 124s → 264s → 294s (~30 tok/s throughout — the model
  is generating the whole time; this is not a stall, it is a spiral).
- E1: three consecutive `Extraction: none` turns after the surgical hint correctly
  rejected bare top-level defs — no code block ever re-emerged.
- E2: extraction stayed `codeblock`, but the duplicate-block breaker fired
  ("Duplicate of turn 6's code block, rejected (strike 1/3)") and each re-emission
  still truncated at cap. Compaction DID fire correctly (ctx 15.8% → 7.0%).

## What works (do not "fix" these)

- Surgical hint on bare top-level defs (E1 turn 3) — correct, actionable message.
- Duplicate code-block circuit breaker (E2 turn 8) — fired as designed.
- Size-triggered compaction (E2) — fired at the forced 6000-token budget.
- Persisted max_tokens escalation — escalated 2048→8192 as designed.

## Root-cause hypotheses (verify before fixing)

H1. `GKH_LLM_REASONING_EFFORT=low` is honored by the server for trivial prompts
    (probe 2026-09-02: 6 completion tokens) but does not prevent reasoning spirals
    on harder tasks; llama.cpp's hard knob for this model family is
    `chat_template_kwargs.enable_thinking=false` (probe: 3 tokens, clean answer).
    GKH (llm.py:201-202,247-248) only sends `reasoning_effort` — no
    enable_thinking/no-think path exists.
H2. No terminal handling for repeated cap-truncation: the driver doubles max_tokens
    and continues; nothing forces a minimal-directive turn ("output ONLY the patch")
    or declares a distinct terminal status after N consecutive truncated turns.
    DOSE_EXCEEDED is the wall-clock coroner, not a diagnosis.

## Fix candidates (choose after E5/E6 triage)

F1. Map `GKH_LLM_REASONING_EFFORT=off|minimal` to
    `chat_template_kwargs={"enable_thinking": false}` for llama.cpp chat-template
    models, live-verified by token-count A/B against the configured endpoint.
F2. Truncation-loop breaker: after 2 consecutive finish_reason=="length" turns with
    no executed code, inject a forced minimal directive; after 3, terminate with a
    distinct status (e.g. TRUNCATION_LOOP) instead of burning to DOSE_EXCEEDED.
F3. E2-class: teach the driver that whole-file `k.write` re-emissions of identical
    content after breaker strikes should shrink to `k.patch` (mandate hint), not
    escalate budget.

## What landed 2026-09-02

- F1 (llm.py): `GKH_LLM_REASONING_EFFORT=off|none` now ALSO sends
  `chat_template_kwargs={"enable_thinking": false}` on both streaming and
  non-streaming chat requests (`_wants_thinking_disabled`, llm.py:47-61);
  low/medium/high and unset behavior unchanged. Tests:
  tests/test_llm.py `test_reasoning_effort_{off,none}_sends_enable_thinking_false*`,
  `test_reasoning_effort_{low,unset}_no_chat_template_kwargs`.
- F2 (driver.py): truncation-loop breaker. `truncation_pending` is set when
  finish_reason=="length"; any successful code/tool execution resets the
  counter. Strike 2 injects a forced minimal directive ("Output only a single
  minimal ```python block that applies the fix" — affirmative phrasing);
  strike 3 terminates with the new episode status TRUNCATION_LOOP
  (driver.py:1076-1097; mapped to org.status "truncation_loop" in
  evolution/supervisor.py:882). Tests: tests/test_driver.py
  `test_truncation_loop_{directive_injected_at_two_strikes,terminates_at_three_strikes,counter_resets_on_successful_execution}`.
- F3 re-scoped after tracing E5: the actual E5 root cause was the DONE-claim
  path, not write-shrink hints. The model's DONE claim rode a naked-def code
  block (sandbox-rejected), so the claim was rejected per the
  DONE-before-execute rule; the model then re-emitted the same failed block
  into the duplicate-strike breaker (stalled_repetition) although the real
  fix had landed on turn 4 and tests were green on turn 5. Fix (driver.py,
  done_rejected branch): after the riding block is processed, run verify_cmd;
  green accepts DONE immediately, red surfaces the failure to the model.
  Tests: tests/test_driver.py
  `test_done_claim_riding_failed_block_accepted_when_verify_green`,
  `test_done_claim_riding_block_stays_rejected_when_verify_red`.

## Gate for closing

Battery E1+E2 (and E5/E6 if same class) re-run green after fix, with the same
workspaces reset to fail-first state by scripts/gkh_battery_setup.sh.
