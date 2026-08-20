# Specification: Continuous Memory Dream Consolidation (`k.dream`)

Date: 2026-08-20  
Status: Accepted / In Progress  
Target Components: `src/grounded_kernel/evolution/dream.py`, `src/grounded_kernel/context_graph.py`, `src/grounded_kernel/kernel.py`

---

## 1. Executive Summary

As agents execute multi-turn tasks across dozens of sessions, persistent memory accumulates:
1. Fragmented closed threads in SQLite (`threads_archive`).
2. Overlapping or redundant incident rules in `data/rule_graph_seed.json`.
3. Stale or low-utility invariants (rotted rules from deprecated API behaviors).

The **Dream Consolidation Engine (`k.dream`)** executes an offline reflection pass to synthesize, deduplicate, and prune persistent memory into compact, high-utility representations without human intervention.

---

## 2. Architecture & Flow

```
Closed Threads & Rule Graph Seed
               │
               ▼
┌────────────────────────────────────────────────────────┐
│ 1. Memory Ingestion & Clustering                       │
│   • Ingests closed threads from SQLite archive         │
│   • Groups overlapping sessions & failure patterns     │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 2. Tri-Phase Reflection Pass                           │
│   • Deduplication: Merges redundant thread summaries   │
│   • Invariant Distillation: Extracts new invariants    │
│   • Rot Pruning: Discards rules with utility < 0.20    │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 3. Atomic Application & SQLite Vacuum                  │
│   • Updates data/rule_graph_seed.json                  │
│   • Writes consolidated threads back to SQLite         │
│   • Runs VACUUM to reclaim disk storage                │
└────────────────────────────────────────────────────────┘
```

---

## 3. Subsystem Specifications

### A. Dream Engine (`MemoryDreamer`)
- Located in `src/grounded_kernel/evolution/dream.py`.
- Core methods:
  - `consolidate_threads(threads: list[dict]) -> tuple[list[dict], list[str]]`: Clusters overlapping thread titles/summaries and distills unified invariants.
  - `prune_rotted_rules(rules: list[dict], min_utility: float = 0.20) -> tuple[list[dict], list[dict]]`: Separates active rules from rotted rules.
  - `run_dream_pass(kernel, dry_run=False) -> DreamReport`: Coordinates the end-to-end dream pass.

### B. Kernel Verb: `k.dream`
- Signature:
  ```python
  def dream(
      self,
      min_utility: float = 0.20,
      dry_run: bool = False,
      archive_db_path: str | Path | None = None,
      budget: int = 400,
  ) -> Response:
  ```
- Operations:
  1. Opens SQLite archive (`threads_archive`).
  2. Ingests closed threads and `data/rule_graph_seed.json`.
  3. Executes `MemoryDreamer.run_dream_pass`.
  4. If not `dry_run`:
     - Rewrites active rules to `data/rule_graph_seed.json`.
     - Updates `threads_archive` in SQLite.
     - Runs `VACUUM` on SQLite archive database.
  5. Returns structured `DreamReport` in `Response.payload`.

---

## 4. Invariants & Verification Guarantees

1. **Zero Data Loss on Active Knowledge**: High-utility rules (utility >= min_utility) and unresolved threads are never deleted.
2. **Deterministic Pruning**: Rule pruning is strictly mathematical based on utility scores updated by compiler/test verification outcomes.
3. **Idempotency**: Running `k.dream()` repeatedly on an already-consolidated database produces zero net changes.
