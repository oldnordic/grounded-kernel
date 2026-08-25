# Implementation Plan: GKH Target Rotation & Iteration Limits

## Phase 1: Fail-First Test Scaffold
- [x] Task 1.1: Create `tests/test_target_rotation.py` testing:
  - Target rotation after `max_stagnation_per_target` attempts
  - Multi-target parsing from `--targets`
  - Dynamic task-aware prompt generation with custom `verify_cmd`
  - Total iteration limit termination
- [x] Task 1.2: Run `tests/test_target_rotation.py` and verify fail-first failures.

## Phase 2: Core Supervisor & CLI Implementation
- [x] Task 2.1: Update `SupervisorMetaAgent.evolve_solution_forever` and `evolve_solution` in `src/grounded_kernel/evolution/supervisor.py` to support `targets: list[str]`, `max_stagnation_per_target: int`, and `max_total_iterations: int`.
- [x] Task 2.2: Update `_build_generation_prompt` to dynamically incorporate `verify_cmd` and active target file.
- [x] Task 2.3: Update `cli.py` to expose `--targets`, `--max-stagnation-per-target`, and `--max-iterations`.

## Phase 3: Verification & Gate Certification
- [x] Task 3.1: Run `tests/test_target_rotation.py` -> 100% pass (3/3).
- [x] Task 3.2: Run full unit test suite -> 297 tests passing cleanly.
- [x] Task 3.3: Adversarial audit with SHA-256 signatures, banned pattern scan, and independent verification.
