# Grounded Kernel Harness (GKH)

A model-agnostic harness where the LLM writes Python against a small, typed verb API;
the grounded local system (`magellan`, `atheneum`, `git`, `cargo`, `pytest`) executes.
The model never sees raw CLI flags or 100k-token prompt dumps.

---

## The Four Core Pillars

1. **SMART (Context as a Variable)**:
   - The codebase, call graphs, and past execution traces sit outside the window in structured databases (`~/.magellan/`, `~/.atheneum/`, SQLite).
   - The model writes Python verbs (`k.investigate`, `k.review_changes`) to inspect slices.
2. **TOKEN-CHEAP (Topological Pager & Microcompaction)**:
   - In-flight context is strictly budgeted across 4 tiers (Invariants, Mind-Map, Working Set, Headroom).
   - Verbose tool outputs auto-compact into L0 structural cards; closed threads archive losslessly to disk.
3. **NOT OVERWHELMING (The Narrow Waist)**:
   - ~30 typed verbs organized by intent (Discovery, Execution, Audit, Context, Skills).
   - Defaults are policy: unified DB paths, depth limits, gate order.
4. **HONEST (Deterministic Receipts & Dual Auditor Floor)**:
   - Every response carries an immutable `Provenance` object with SHA-256 command receipts.
   - Deliverables are verified by independent AST/regex banned-scanners and hermetic subprocess test execution (`k.audit_deliverables`).

---

## Authoritative Documentation

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — Component topology, data flow, order of operations, and persistence map.
- [`API.md`](API.md) — Comprehensive verb reference, arguments, and data contracts.
- [`INVARIANTS.md`](INVARIANTS.md) — Ground-truth zero-tolerance rules (no stubs, no fake receipts, budget ceilings).
- [`CHANGELOG.md`](CHANGELOG.md) — Chronological release history.

---

## Quickstart & Core Verbs

```python
from grounded_kernel import connect

# Connect to project index and kernel
k = connect("magellan", cwd="/home/feanor/Projects/magellan")

# 1. Topological Context & Thread Lifecycle
k.open_thread("fix-gdn-cache", "Fix Conv1D Cache Alignment", invariants=["Zero state drift"])
k.compile_context(max_tokens=4096)

# 2. Grounded Code Discovery
k.investigate("run_watcher", budget=400)      # Find definition + callers + callees in one packet
k.impact("step_conv1d", depth=3, budget=400)  # Blast radius & affected records
k.recall("Conv1D Cache Defect", budget=300)   # Atheneum memory search

# 3. Execution & Verification Gate
k.verify(scope="narrow")                      # cargo fmt / check / test in subprocess
k.audit_deliverables(".")                     # Deterministic banned-pattern scan + test re-execution

# 4. Composite Plugins & Memory Dreaming
k.compose_plugin("audit_and_fix", "Run git diff audit and cargo test")
k.dream(min_utility=0.20)                     # Deduplicate closed threads & prune rotted rules

# 5. Close & Archive Thread to Disk
k.close_thread("fix-gdn-cache", summary="Fixed cache index and verified with 16 tests passing")
```

---

## Running Verification Tests & Live Benchmarks

Real tests with zero mocks running against local Magellan, Atheneum databases, and local LLM (`llama.cpp`):

```bash
cd /home/feanor/Projects/grounded-kernel

# 1. Run full unit & integration test suite (215 tests, 100% passing)
.venv/bin/pytest tests/

# 2. Run live local LLM tests (ContextGraph, Pager & Self-Evolution on Qwen3.6-35B)
.venv/bin/pytest tests/test_live_context_graph_llm.py tests/test_live_multiturn_pager_llm.py tests/test_live_evolution_llm.py -v -s

# 3. Run empirical A/B evaluation against local llama.cpp
.venv/bin/python -m grounded_kernel.ab_eval run --limit 5 --output live_eval_results.jsonl
.venv/bin/python -m grounded_kernel.ab_eval report --input live_eval_results.jsonl
```


