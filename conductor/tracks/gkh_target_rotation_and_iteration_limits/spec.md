# Track Specification: GKH Target Rotation, Per-File Iteration Limits & Task-Aware Mandates

## 1. Overview
This track prevents autonomous evolutionary loops in GKH from getting trapped in target monocultures (e.g. spending 9 hours stuck on a single file without progress). It introduces multi-target candidate rotation, per-target stagnation thresholds, campaign-wide iteration bounds, and task-aware prompt generation that directs worker subagents to use the exact verification command.

---

## 2. Functional Requirements

### FR1: Multi-Target Parsing & Stagnation Rotation (`supervisor.py` & `cli.py`)
- Support `--targets` (comma-separated list of candidate files, e.g. `src/backend_hip.rs,src/moe_hybrid_pin.rs,src/runner.rs`) alongside `--target`.
- Introduce `--max-stagnation-per-target N` (default: 3). If $N$ consecutive candidate mutations on the active target file produce no keep, GKH marks the target as stagnant, rolls back the Git tree cleanly, and rotates the focus to the next target file in the candidate list.
- Introduce `--max-iterations N` (default: 15 for bounded runs, or explicit `--forever`). When $N$ total iterations are completed, the campaign terminates cleanly and prints a final comparison receipt.

### FR2: Task-Aware Dynamic Episode Mandates (`supervisor.py`)
- Replace the hardcoded `test_bug.py`/`pytest` instructions in `_build_generation_prompt` with a dynamic mandate tailored to the actual `verify_cmd` and project type:
  - If `verify_cmd` is provided (e.g. `bash scripts/fitness_gate.sh` or `cargo test`): instruct worker to inspect the target file, apply precise AST patches via `k.patch`, and verify directly with `k.exec(verify_cmd)`.
  - Provide a clear phase budget per turn (e.g. Turns 1-2: Read & locate; Turns 3-5: Patch target file; Turns 6-8: Run verify_cmd and confirm gate pass).

### FR3: Structured Walk-Away Summary & Verification Receipts
- Log target rotations, per-target keep/discard ratios, and final champion score in `results.tsv` and `SupervisorMetaAgent` output.

---

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** Zero `todo!`, zero `unimplemented!`, zero stubs, zero warning suppressions.
- **Fail-First TDD:** Write unit tests in `tests/test_target_rotation.py` proving target rotation and dynamic mandate generation before implementing.
- **Regression Invariant:** Full test suite (294+ unit tests) must pass with zero failures.
