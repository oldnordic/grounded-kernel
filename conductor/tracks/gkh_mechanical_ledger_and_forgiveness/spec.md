# Track Specification: GKH Mechanical Task Ledger, Forgiveness Layer & Auditability

## 1. Overview
This track resolves the multi-turn attention decay and execution brittleness observed when running 27B-class coding models in GKH. It introduces a deterministic, receipt-driven GCOT task ledger (preventing drift and premature DONE claims), a forgiving action layer (`k.edit` with fuzzy anchoring, surgical 1-2 line error hints instead of raw stack traces, kwarg normalization), and full end-to-end integration tests with structured telemetry.

---

## 2. Functional Requirements

### FR1: Mechanical Receipt-Driven GCOT Task Ledger (`driver.py` & `context_graph.py`)
- **Deterministic Checkoffs:** The task ledger checklist is updated *strictly by mechanical rules reading execution receipts* (`CommandReceipt`), never by LLM prose interpretation.
  - `k.read` receipt $\to$ updates `[x] Inspect target file`.
  - `k.edit` / `k.patch` receipt $\to$ updates `[x] Apply code changes`.
  - `k.verify` / `k.exec(verify_cmd)` receipt $\to$ updates `[x] Run verification gate`.
- **Pinned 4-Line Status Header:** Injects a compact, unbloated 4-line status card into the turn prompt:
  ```
  [GCOT ACTIVE TASK LEDGER]
  [x] Step 1: Inspect target (Done)
  [ ] Step 2: Implement fix (IN PROGRESS)
  [ ] Step 3: Verify with verify_cmd (PENDING)
  Steer: Step 1 verified. Focus on Step 2.
  ```
- **Premature Done/Unknown Refusal:** If model claims `DONE` while verification is `PENDING`, intercept with a 1-line steer refusing completion until the gate executes.

### FR2: The Forgiveness Layer (`kernel.py` & `driver.py`)
- **Forgiving `k.edit` Verb:** Add `k.edit(path, search, replace, budget=400)` supporting fuzzy line matching, trailing whitespace tolerance, and automatic line-number anchoring alongside `k.patch`.
- **Surgical 1-Line Error Feedback:** Catch exceptions in the sandbox execution loop and return concise, actionable 1-2 line error hints (e.g. `[k.patch error] Target text not found in src/foo.rs. Found near line 42: '<snippet>'. Try k.read('src/foo.rs', start=35, end=50) to verify.`) instead of dumping 200-line Python exception tracebacks.
- **Kwarg Normalization:** Allow natural parameter aliases across all core verbs (`start_line`/`start`, `end_line`/`end`, `file`/`path`, `file_path`/`path`).

### FR3: Full Logs, Structured Telemetry & E2E Verification (`qa.py`, `harness_telemetry.py`)
- Log all receipt state transitions, GCOT ledger checks, and error interceptions into structured telemetry (`telemetry.json` / events).
- Provide real end-to-end integration tests (`tests/integration/test_lean_loop_e2e.py`) verifying that a simulated multi-turn coding problem converges in $\le 3$ turns with 0 drift and 0 repetition strikes.

---

## 3. Non-Functional & Quality Contract
- **Zero-Fake / Zero-Stub Floor:** All functions wired and reachable from live CLI / pipeline entry points.
- **Fail-First TDD:** Every feature covered by unit tests failing before implementation and passing after.
- **Regression Invariant:** Full test suite (604+ tests) passing with 0 failures under `uv venv`.
