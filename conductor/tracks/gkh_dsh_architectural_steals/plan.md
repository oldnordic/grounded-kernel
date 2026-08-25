# Implementation Plan: GKH DSH Architectural Steals

## Phase 1: Fail-First Test Scaffold
- [x] Task 1.1: Create `tests/test_dsh_steals.py` asserting:
  - Plugin unregistration and checkpoint unwinding
  - Typed event subscription and emission across driver turns
  - `k.inspect_tree()` and `gkh inspect` formatted output
- [x] Task 1.2: Run `test_dsh_steals.py` and verify all tests fail as expected.

## Phase 2: Reversible Plugin Unwind
- [x] Task 2.1: Add `unregister_plugin`, `checkpoint`, and `rollback_to_checkpoint` to `PluginManager` in `src/grounded_kernel/plugins/__init__.py`.
- [x] Task 2.2: Add `k.unregister_plugin()` and connect episode-level checkpointing in `SupervisorMetaAgent`.

## Phase 3: Typed Lifecycle Event Seams
- [x] Task 3.1: Create `src/grounded_kernel/events.py` with `EventBus` and dataclass events.
- [x] Task 3.2: Wire event emission into `driver.py` (`run_agent_loop`).

## Phase 4: Composed-Tree Introspection
- [x] Task 4.1: Add `inspect_tree` method to `Kernel` in `src/grounded_kernel/kernel.py`.
- [x] Task 4.2: Add `gkh inspect` subcommand to `cli.py` rendering the composed tree.

## Phase 5: Verification & Gate Certification
- [x] Task 5.1: Run `tests/test_dsh_steals.py` -> 100% pass (3/3).
- [x] Task 5.2: Run full test suite (`python -m unittest discover -s tests`) -> 294 passed, 0 failed.
- [x] Task 5.3: Update Conductor track status to `COMPLETED`.
