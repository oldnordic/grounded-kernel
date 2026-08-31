# Track Implementation Plan: GKH Mechanical Task Ledger, Forgiveness Layer & Auditability

## Phase 1: Fail-First Unit Tests (TDD)
- [x] Task 1.1: Write fail-first tests in `tests/test_mechanical_ledger.py` for receipt-driven task state transitions, pinned 4-line status formatting, and premature `DONE` refusal.
- [x] Task 1.2: Write fail-first tests in `tests/test_forgiveness_layer.py` for `k.edit` (fuzzy search/replace), surgical error hints, and kwarg normalization.
- [x] Task 1.3: Run tests and confirm all new tests fail (RED).

## Phase 2: Implement Mechanical GCOT Task Ledger (FR1)
- [x] Task 2.1: Implement `MechanicalTaskLedger` in `src/grounded_kernel/events.py` / `context_graph.py` parsing `CommandReceipt` stream.
- [x] Task 2.2: Wire ledger into `driver.py` (`GCOTWatcher`), injecting the pinned 4-line status card and intercepting premature `DONE` claims.
- [x] Task 2.3: Run `tests/test_mechanical_ledger.py` and confirm all tests pass (GREEN).

## Phase 3: Implement Forgiveness Layer & Surgical Error Handling (FR2)
- [x] Task 3.1: Implement `k.edit` in `src/grounded_kernel/kernel.py` with whitespace tolerance and fuzzy anchoring.
- [x] Task 3.2: Implement kwarg normalizer in `src/grounded_kernel/driver.py` and `kernel.py`.
- [x] Task 3.3: Replace raw stack trace formatting in `driver.py` with 1-2 line surgical feedback hints.
- [x] Task 3.4: Run `tests/test_forgiveness_layer.py` and confirm all tests pass (GREEN).

## Phase 4: E2E Integration & Telemetry Verification (FR3)
- [x] Task 4.1: Write and run real end-to-end integration test in `tests/integration/test_lean_loop_e2e.py`.
- [x] Task 4.2: Emit structured telemetry for ledger transitions and error interventions in `harness_telemetry.py`.
- [x] Task 4.3: Run full regression suite (`.venv/bin/pytest tests/`) and verify 100% green.

## Phase 5: Adversarial Review & Zero-Fake Verification
- [x] Task 5.1: Execute adversarial audit on all modified files, confirming zero stubs, call-graph reachability, and receipt numstats.
