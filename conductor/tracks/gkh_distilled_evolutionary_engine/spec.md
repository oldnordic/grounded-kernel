# Track Specification: GKH Distilled Evolutionary Engine (Autoresearch + Hyperloom + Darwinian + OpenEvolve)

## 1. Overview
This track distills the foundational patterns of four major autonomous discovery systems into a unified, lean, production-grade evolutionary engine within GKH:
1. **Autoresearch (Karpathy)**: The frozen evaluation contract (1 mutable target file, 1 read-only benchmark gate, fixed candidate time budget, immutable `results.tsv` ledger).
2. **Hyperloom (AMD)**: Hardware/RDNA-aware generation prompts (Wave32 WMMA, LDS register pressure, $\le 71$ VGPR bounds) and critic-guided architectural exploration.
3. **Darwinian Evolver**: Strict selection pressure with instant git rollbacks on failed/regressed mutations and automatic multi-target stagnation rotation.
4. **OpenEvolve**: Lineage graph recording (parent-to-child AST/diff lineage) and multi-objective Pareto scoring (speedup vs code simplicity vs memory).

---

## 2. Functional Requirements

### FR1: Autoresearch Frozen Evaluation Contract (`evolution/supervisor.py`, `evolution/fitness.py`)
- **Immutable Gate**: Enforce that the verification/benchmark script (`verify_cmd` / `bench.sh`) is frozen and cannot be modified by the agent.
- **Fixed Wall-Clock Budget**: Each mutation candidate is evaluated under a strict, configurable execution timeout (e.g. 60s per candidate).
- **Append-Only Experiment Ledger**: Automatically record every candidate's metadata, git commit/diff hash, compile verdict, speedup/loss metric, and keep/discard decision into `results.tsv`.

### FR2: Hyperloom Hardware & Critic Templates (`evolution/mutator.py`)
- Provide hardware-specific prompt prompts:
  - RDNA3/3.5 (`gfx1100`, `gfx1151`) Wave32 WMMA intrinsic rules and memory alignment.
  - Memoria symbolic math invariants and zero-copy data structure guidelines.
- Support critic feedback loops: evaluate candidate diffs for architectural boldness and algorithmic invariants before compilation.

### FR3: Darwinian Selection & Instant Rollbacks (`evolution/supervisor.py`)
- **Instant Clean Rollback**: If a mutation fails compilation, fails the gate, or drops performance below the champion threshold, immediately execute a clean git rollback (`git checkout -- <target>`), preventing dirty worktree pollution.
- **Stagnation Rotation**: When $N$ consecutive mutations on a single file produce no keep (default: $N=3$), mark target as stagnant and rotate to the next candidate file in `--targets`.

### FR4: OpenEvolve Lineage & Pareto Tracking (`evolution/learning_log.py`)
- Log full ancestry trees in SQLite: record parent candidate hash, mutation diff, and fitness metrics across generations.
- Multi-objective Pareto tracking: compute Pareto dominance over (1) latency/speedup, (2) code deletion/simplicity metric, and (3) memory/VRAM footprint.

---

## 3. Non-Functional & Quality Contract
- **Resource Safety**: Enforce Cargo job limits (`-j 4`) and sequential test execution (`-- --test-threads=1`) on all compile and verification steps.
- **Zero-Stub / Zero-Fake Policy**: Zero `todo!`, zero `unimplemented!`, zero hardcoded returns in production paths.
- **Fail-First TDD**: Implement unit tests, integration tests, and full end-to-end regression tests in `tests/evolution/` and `tests/integration/`.
- **Suite Invariant**: All 613+ tests passing with 0 failures under `uv venv`.
