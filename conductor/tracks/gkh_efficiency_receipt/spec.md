# Track Specification: GKH Efficiency Receipt — Token Economics Telemetry

## 1. Overview
GKH already records raw token usage per generation (`learning_log.tokens_used`, `driver.py` usage accumulation) but cannot answer the economic question: **is this harness efficient, or does it burn as many tokens as any other harness?** This track adds a per-campaign efficiency receipt with frozen metrics, computed outside the agent's reach, plus per-generation past-context (recall) telemetry. It is the decision instrument for whether external API models (e.g. kimi k3 via paid credits) are economically viable inside GKH.

---

## 2. Functional Requirements

### FR1: Per-Generation Recall Telemetry (`evolution/supervisor.py`, event bus)
- Count `k.recall`, `k.recall_rules`, `k.recall_thread` invocations per generation by subscribing to the kernel event bus (no driver changes — observation only).
- Record `recall_calls`, `recall_tokens_injected` (sum of chars//4 of recalled payloads) in the generation record alongside `tokens_used`.
- Honest zero: a generation with no recalls records 0, not null.

### FR2: Campaign Efficiency Receipt (`evolution/learning_log.py`, new `efficiency.py`)
New receipt emitted at campaign end (and queryable via `gkh status --efficiency`):
- `tokens_per_kept_mutation` = total tokens / keeps (INF if 0 keeps — reported as INF, never hidden)
- `tokens_per_gate_pass` = total tokens / generations whose gate passed
- `prompt_mass_per_turn` = mean estimated prompt tokens per turn (already estimated in driver)
- `recall_calls_per_generation`, `recall_tokens_per_generation`
- `completion_share` = completion_tokens / total_tokens (output vs input balance)
- All numbers read from the learning-log SQLite + results.tsv, never recomputed by the model.

### FR3: Server-Reported Cache Telemetry (honest-abstain)
- Where the LLM endpoint reports prefix/prompt-cache hits (OpenAI-compatible `usage` extensions), record them; where it does not, record `{"available": false, "reason": ...}`. No estimation, no fabrication.

### FR4: Frozen External Yardstick (`opencode_eval.py`)
- A fixed 5-task battery (frozen in `tests/fixtures/efficiency_battery/`) runnable as `gkh eval efficiency-battery` producing a side-by-side receipt: GKH vs OpenCode prompt/completion tokens per task, per the existing `opencode_eval` aggregation. Battery is frozen — changing it is a new track.

---

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs, zero `todo!`, zero placeholders, no suppressed warnings. Metrics must come from recorded data, never model estimates (per `_REPORTING_DISCIPLINE.md`).
- **Fail-First TDD:** `tests/test_efficiency_receipt.py` written first, proving: recall counting from event bus, INF on zero keeps, honest-abstain on missing cache telemetry, receipt schema stability.
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite must stay green (currently 339+).
- **Out of scope:** changing driver prompting, compaction, or recall behavior — this track is measurement only.
