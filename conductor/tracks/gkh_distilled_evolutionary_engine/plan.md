# Track Implementation Plan: GKH Distilled Evolutionary Engine

## Phase 1: Fail-First Unit Tests (TDD)
- [x] Task 1.1: Write fail-first tests in `tests/evolution/test_autoresearch_contract.py` verifying frozen gate immutability, execution timeout enforcement, and `results.tsv` append formatting.
- [x] Task 1.2: Write fail-first tests in `tests/evolution/test_darwinian_selection.py` verifying instant git rollback on regression, keep thresholding, and stagnation rotation.
- [x] Task 1.3: Write fail-first tests in `tests/evolution/test_openevolve_pareto.py` verifying lineage graph recording and multi-objective Pareto dominance scoring.
- [x] Task 1.4: Run tests and confirm all new tests fail (RED).

## Phase 2: Implement Autoresearch Contract & Darwinian Rollbacks (FR1 & FR3)
- [x] Task 2.1: Implement strict frozen evaluation and timeout bounds in `src/grounded_kernel/evolution/fitness.py` and `supervisor.py`.
- [x] Task 2.2: Implement append-only `results.tsv` structured logging in `src/grounded_kernel/evolution/supervisor.py`.
- [x] Task 2.3: Implement instant git clean rollback and stagnation target rotation in `src/grounded_kernel/evolution/supervisor.py`.
- [x] Task 2.4: Run `tests/evolution/test_autoresearch_contract.py` and `tests/evolution/test_darwinian_selection.py` and confirm GREEN.

## Phase 3: Implement Hyperloom Templates & OpenEvolve Pareto Lineage (FR2 & FR4)
- [x] Task 3.1: Implement hardware/RDNA critic templates in `src/grounded_kernel/evolution/mutator.py`.
- [x] Task 3.2: Implement multi-objective Pareto scoring and lineage graph archiving in `src/grounded_kernel/evolution/learning_log.py`.
- [x] Task 3.3: Run `tests/evolution/test_openevolve_pareto.py` and confirm GREEN.

## Phase 4: Full E2E Integration & Regression Verification
- [x] Task 4.1: Write and run full end-to-end integration test in `tests/integration/test_distilled_evolution_e2e.py` verifying a multi-generation optimization campaign.
- [x] Task 4.2: Run full regression test suite (`.venv/bin/pytest tests/`) and verify 100% green across all 613+ tests.

## Phase 5: Adversarial Audit & Conductor Review
- [x] Task 5.1: Execute adversarial review to verify zero stubs, call-graph reachability, and complete git receipts.
