# Track Specification: GKH Native Tool-Calling Mode — Verbs as Function Calls

## 1. Overview
A/B evidence (2026-08-26, discovery 943055): same model, same task, same gate — opencode landed the phase1a port in one session via native tool calls; GKH's code-block interface failed 6 runs. Every failure shape mapped to the parse-guessing indirection (ghost writes, interface errors, syntax-fighting). This track exposes GKH verbs as native OpenAI function-calling tools where the endpoint supports it, with the code-block interface kept as fallback.

**Design constraints (hard, memory 943057):** scoped tool sets per phase (never the full 60-verb catalog); tools JSON kept small so prefix caching makes per-request cost ~zero; `tool_choice: auto` (model keeps full freedom of prose/thinking/abstention); code-block mode remains for endpoints without tool_call.

## 2. Functional Requirements

### FR1: Tool-Calling Transport (`llm.py`)
- When enabled, requests include `tools: [...]` + `tool_choice: "auto"`; responses parsed for `tool_calls` (OpenAI format: `{type:"function", function:{name, arguments}}`).
- Streaming support: accumulate tool_call deltas per OpenAI streaming semantics (index-keyed accumulation).
- Endpoint capability: env `GKH_TOOL_CALLING=1` enables; `0` forces code-block mode; `auto` (default) probes once with a trivial request and caches the verdict per endpoint (honest fallback on HTTP 400/unsupported).

### FR2: Scoped Verb Schemas (`kernel.py`, new `tool_schemas.py`)
- Per-phase verb sets (≤12 verbs each): DIRECTOR (read, investigate, search, impact, map_repo, exec), INVESTIGATOR (read, investigate, search, impact, navigate, exec), MUTATOR (read, write, patch, exec, investigate, ci, git_status, git_diff), QA (read, exec, audit_deliverables, verify, ci), EVOLVE-WORKER (read, write, patch, exec, investigate, recall*, navigate).
- Each schema: name, one-line description (≤120 chars — leanness rule), JSON-schema params matching the verb signature.
- Schema generation is derived from the existing verb registry — no duplicated hand-maintained lists that can drift.

### FR3: Execution Bridge (`driver.py`)
- Native tool_calls execute through the SAME verb dispatch as code-block calls: identical Response objects, receipts, event-bus emissions (RecallEvent, GCOT counters), and read-refusal law.
- Multiple tool_calls per message: execute in model order (dsh scheduler semantics: results returned in order; no fabrication of results).
- A turn with both prose and tool_calls: prose is kept as the assistant message; tool results returned as tool-role messages.

### FR4: Fallback & Honest Degradation (`driver.py`, `llm.py`)
- Endpoint rejects tools (400/unsupported) or model never emits tool_calls after 2 turns → fall back to code-block mode for the rest of the session, record `tool_mode: native|codeblock|fallback` in the generation record + efficiency receipt.

### FR5: A/B Regression Proof (tests + frozen battery)
- Mock-server tests: native tool_call response → verb executed with correct args; streaming deltas assembled; fallback on 400; scoped schema per phase correct; code-block mode untouched when GKH_TOOL_CALLING=0.
- The frozen phase1a battery (gkh-rust track) is the E2E proof: native mode must land the port (documented in campaign results), code-block mode's failure is the recorded baseline.

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs/placeholders; capability probes must be real HTTP calls, never assumed.
- **Fail-First TDD:** `tests/test_native_tool_calling.py` first.
- **Leanness:** per-phase schema ≤ 12 verbs; each description ≤ 120 chars; total schema per request ≤ 3KB (prefix-cache friendly).
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite green (currently 398).
- **Out of scope:** changing verb semantics, the code-block parser, detector patterns, or any GCOT behavior (native calls flow through the same law: read-refusal, gate protection, telemetry).
