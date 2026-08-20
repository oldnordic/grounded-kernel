# Grounded Kernel Harness (GKH) Changelog

All notable changes to the Grounded Kernel Harness are documented in this file.

---

## [0.4.7] - 2026-08-20

### Added
- **Continuous Memory Dream Consolidation (`k.dream`)** (`src/grounded_kernel/evolution/dream.py`, `kernel.py`):
  - `MemoryDreamer.consolidate_threads`: Scans closed threads in SQLite archive (`threads_archive`), merges overlapping session summaries, and distills verified invariant rules.
  - `MemoryDreamer.prune_rotted_rules`: Discards low-utility rules (< 0.20) from `data/rule_graph_seed.json`.
  - `k.dream(min_utility=0.20, dry_run=False)`: Coordinates complete memory consolidation pass, rewrites clean rules/threads, and runs SQLite `VACUUM` to reclaim disk storage.
  - Locally saved design spec: `docs/design/2026-08-20-continuous-memory-dream-consolidation.md`.
- **Test Suite Expansion**:
  - **215 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.6] - 2026-08-20

### Added
- **Multi-Tool Composite Plugin Synthesis** (`src/grounded_kernel/evolution/mutator.py`, `kernel.py`, `plugins/__init__.py`):
  - `ReflectiveMutator.synthesize_composite_plugin(plugin_name, workflow_description)`: Programmatically synthesizes AST-valid Python plugins that orchestrate multiple kernel verbs in a single in-memory execution graph.
  - `k.compose_plugin(name, workflow_spec, code=None)`: Evaluates candidate composite code against `EvolutionGate`, registers to `k.plugins.{name}`, persists to disk, and saves in Atheneum memory.
  - Locally saved design spec: `docs/design/2026-08-20-multi-tool-composite-plugins.md`.
- **Test Suite Expansion**:
  - **212 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.5] - 2026-08-20

### Added
- **Live Rule-Guided GCOT Driver Steerage & Outcome Settlement** (`src/grounded_kernel/driver.py`):
  - `run_agent_loop(guided=True)`: Recalls high-utility rules (`k.recall_rules`) and injects them as active reinforced invariants into the system prompt and `ContextGraph`.
  - In-flight GCOT Interception: Routes turn completions through `llm.guided_complete` to detect and steer banned reasoning patterns before execution.
  - Autonomous Outcome Settlement: Calls `k.settle_interventions` and rewards/penalizes active rules via `k.rule_outcome` on `PASS`/`FAIL` audit results.
  - Locally saved design spec: `docs/design/2026-08-20-live-rule-guided-gcot-driver.md`.
- **Test Suite Expansion**:
  - **209 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.4] - 2026-08-20

### Added
- **Multi-Agent Shared ContextGraph DAG & Atomic Sub-Thread Merging** (`src/grounded_kernel/context_graph.py`, `spawn_worker.py`, `kernel.py`):
  - `ContextGraph.export_subthread(thread_id)`: Serializes sub-thread DAG nodes and edges into exportable payload.
  - `ContextGraph.merge_subthread(subthread_data, parent_thread_id)`: Atomically merges child sub-thread into parent ContextGraph and links cross-thread `subtask_of` edge.
  - `ContextGraph.archive_rejected_subthread(subthread_data, reason)`: Isolates failed/rejected sub-threads directly into SQLite archive, preventing contamination of parent active working set.
  - `k.spawn` Integration: Child worker process records receipts into scoped sub-thread, exports in manifest, and parent automatically merges on verification acceptance (`k.rerun`).
- **Test Suite Expansion**:
  - **208 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.3] - 2026-08-20

### Added
- **Live Plugin Synthesis & Atheneum Memory Persistence** (`src/grounded_kernel/plugins/__init__.py`, `kernel.py`):
  - `k.register_plugin_code(name, code, purpose=None, budget=400)`: Compiles Python code with `ast.parse`, verifies manifest contract, saves to disk (`~/.grounded_kernel/plugins/{name}.py`), writes to Atheneum memory (`gkh_plugin_{name}`), and registers handle live.
  - `k.load_persisted_plugins(budget=400)`: Scans disk and Atheneum memory to mount all saved plugins across sessions.
  - Auto-Persistence on `k.evolve_plugin`: Automatically persists `ACCEPTED` plugin mutations to disk and Atheneum.
- **A/B Benchmark-Driven Autonomous Evolution (`ab_eval.py evolve`)**:
  - `python -m grounded_kernel.ab_eval evolve --input eval_results.jsonl --limit 3`: Automated loop mining eval failure traces with `TrajectoryMiner`, synthesizing mutations with `ReflectiveMutator`, and evaluating against held-out benchmark tasks via `EvolutionGate`.
- **Test Suite Expansion**:
  - **205 passed unit/integration tests** (`pytest tests/`) + **2 live LLM self-evolution tests** (`tests/test_live_evolution_llm.py`).

---

## [0.4.2] - 2026-08-20

### Added
- **Autonomous Self-Evolution Engine** (`src/grounded_kernel/evolution/`):
  - `TrajectoryMiner` (`miner.py`): Extracts execution traces, command receipts, and failure points from ContextGraph threads and session histories.
  - `StateInvariantPredictor` (`invariants.py`): Evaluates abstract state transitions and receipt contracts to flag semantic divergence.
  - `ReflectiveMutator` (`mutator.py`): Performs trace-grounded reflective code/recipe mutations.
  - `MultiObjectiveFitness` (`fitness.py`): Evaluates accuracy, token efficiency, and enforces the zero-tolerance anti-cheat floor.
  - `EvolutionGate` (`gate.py`): Regression-locked gating for evolved skills and plugins.
- **New Self-Evolution Kernel Verbs**:
  - `k.evolve_skill()` and `k.evolve_plugin()`.
- **Self-Evolution Test Suite** (`tests/test_evolution.py`):
  - 12 comprehensive unit and integration tests passing sequentially.

---

## [0.4.1] - 2026-08-20

### Added
- **Multi-Turn Context Paging (`ContextPager`)** (`src/grounded_kernel/driver.py`):
  - In-flight microcompaction stripping `<thought>` blocks on turns > 1 turn old.
  - Dynamic tool observation truncation protecting prompt token budget headroom.
- **A/B Benchmark Evaluation Runner** (`src/grounded_kernel/ab_eval.py`):
  - Head-to-head empirical evaluation harness comparing raw LLM completion against Grounded Kernel agent loop.
  - Automated report generator computing success rate, wrong claim rate, abstention, and token efficiency.
- **Live Local LLM Verification (`Qwen3.6-35B` on `llama-server`)**:
  - Live execution receipts and empirical evaluation against local `llama.cpp` endpoint (`http://127.0.0.1:8080/v1`).
- **Robust Code Extraction & Abstention Steering**:
  - AST-validated bare text extraction in `_extract_code_block` preventing syntax errors on natural language thoughts.
  - Enhanced system prompt and repetition feedback steering negative probes to honest `UNKNOWN` exits.

---

## [0.4.0] - 2026-08-20

### Added
- **Topological ContextGraph & Thread Archival** (`src/grounded_kernel/context_graph.py`):
  - In-memory DAG representing ideas, decisions, symbols, and receipts with typed edges (`depends_on`, `modifies`, `verifies`, `refutes`, `subtask_of`).
  - 4-Tier token budget compiler (`compile_context(max_tokens)`):
    - Tier 0: Root Invariants
    - Tier 1: Active Thread Mind-Map + Collapsed 1-Line Thread Summary Cards
    - Tier 2: Paged Working Set (Nodes & Receipts) with automatic L0 microcompaction
    - Tier 3: Output Headroom
  - Lossless SQLite thread persistence (`threads_archive`, `thread_nodes_archive`) and demand-paging (`recall_thread`).
- **New Kernel Verbs**:
  - `k.open_thread()`, `k.close_thread()`, `k.recall_thread()`, `k.compile_context()`.
- **Live Local LLM Integration Tests** (`tests/test_live_context_graph_llm.py`):
  - 7-step live lifecycle verification against local `Qwen3.6-35B` on `llama-server`.
- **Authoritative System Documentation**:
  - `ARCHITECTURE.md`, `API.md`, `INVARIANTS.md`, and updated `README.md`.

---

## [0.3.0] - 2026-08-18

### Added
- **Guided Chain-of-Thought (GCOT) Interception** (`src/grounded_kernel/rules.py`):
  - Real-time reasoning interceptor matching banned thought patterns (`defer-work`, `stub-risk`, `skip-tests`).
  - Real-time steering prompts to maintain alignment before output generation.
  - Utility accrual and outcome feedback via `k.settle_interventions()`.
- **Reasoning Token Headroom & Parameter Normalization** (`src/grounded_kernel/llm.py`):
  - Enforced `max_tokens` / `max_completion_tokens` parameter compatibility for reasoning models.

---

## [0.2.0] - 2026-08-15

### Added
- **Dual Auditor Pair & Security Audit Floor** (`src/grounded_kernel/audit.py`, `audit_security.py`):
  - AST/regex banned-pattern detection scanning git diffs.
  - Hermetic test runner re-execution in isolated subprocesses.
  - Secret scanning (masked), dangerous syscall checks, and manifest delta verification.
- **Learned Skills & Subagent Spawn**:
  - `k.learn_skill()`, `k.run_skill()`, and `k.spawn()` with mandatory parent `k.rerun()` verification.

---

## [0.1.0] - 2026-08-10

### Added
- Initial Grounded Kernel narrow waist (`k.investigate`, `k.search`, `k.impact`, `k.review_changes`, `k.verify`, `k.recall`, `k.rerun`).
- Provenance enforcement and `CommandReceipt` capture.
- Magellan and Atheneum CLI connectors.
