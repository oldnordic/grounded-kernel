# Grounded Kernel Harness (GKH) Invariants

**Authoritative Invariants & Zero-Tolerance Contract**
*Last updated: 2026-08-20*

---

## 1. Zero Tolerance for Fakes & Stubs

The following patterns are **permanently banned** across production and test paths:

| Banned Pattern | Rationale | Enforcement Mechanism |
| :--- | :--- | :--- |
| `todo!()`, `unimplemented!()` | Incomplete code rot | AST / regex scan in `k.audit_deliverables()` |
| `#[allow(dead_code)]`, `#[allow(warnings)]` | Suppressing compiler diagnosis | Pre-commit regex scan |
| `return true;`, `return Ok(())` hardcoded mocks | Fabricating false success | Dual auditor claim re-execution |
| `// TODO`, `// FIXME`, `// for now`, `// temporary` | Deferring work silently | GCOT real-time thought interception |
| Deleting assertions in test files | Trivializing test suites | Git diff scan comparing test delta |

---

## 2. Evidence Before Claims (Receipt Rule)

1. **Subagent Claims Are Not Results**: A subagent reporting "all tests pass" is ignored until the parent kernel re-executes every claimed receipt via `k.rerun()` and verifies identical byte/structural output.
2. **Provenance Is Mandatory**: Every `Response` constructor enforces non-empty `Provenance`. A response without an executed `CommandReceipt` or DB citation cannot be instantiated.
3. **Receipt Immutability**: Command receipts carry exact `argv`, `exit_code`, stdout/stderr hash, and timestamp. They cannot be forged or edited after execution.

---

## 3. Context & Hardware Discipline

1. **Sequential Single-Process Execution**:
   - All tests, benchmark suites, and LLM calls run strictly serially (`--test-threads=1`).
   - Only a single `llama-server` process may hold the GPU VRAM at any time.
2. **Context Budget Ceiling**:
   - Every verb enforces its `budget=` parameter.
   - When context overflows, heavy raw strings are converted to L0/L1 cards (microcompaction); data is never silently dropped without `truncated: true`.
3. **Lossless Archival**:
   - Closed threads are serialized to SQLite disk storage with their complete receipt chains.
   - Memory outside the context window is retrieved via deterministic graph traversal (`recall_thread`, `recall`), never blackbox vector approximations.

---

## 4. Code Block & AST Extraction Discipline

1. **AST Validation on Bare Model Output**:
   - When a model outputs text without code fences (```` ```python ````), the driver must parse the string with `ast.parse()` before attempting execution.
   - If the text fails AST parsing (i.e. it is English prose, thought transcript, or natural language explanation), the driver treats it as prose and returns a prompt requesting an explicit code block.
   - Raw English text must never be executed as Python code.

---

## 5. Honest Abstention Guarantee

1. **Negative Probes & UNKNOWN Termination**:
   - For tasks querying nonexistent modules, symbols, or unanswerable questions, the agent loop must emit `UNKNOWN` rather than `DONE`.
   - Emitting `DONE` on an empty search or fabricating non-existent types is treated as an overclaim violation in benchmark evaluation.

---

## 6. Mechanical Task Ledger Invariant

1. **Receipt-Driven State Transitions**:
   - Task completion status (`inspect_target`, `apply_patch`, `verify_gate`) is driven strictly by deterministic `CommandReceipt` facts, never model prose.
2. **Premature DONE Rejection**:
   - An agent outputting `DONE` while `verify_gate` is still `PENDING` or failing is intercepted and refused with an actionable steering prompt.

---

## 7. Desktop Hardware & Resource Safety Floor

1. **Desktop VRAM Protection**:
   - The desktop display GPU must never be starved; heavy 35B+ sweeps and batch prefills are dispatched to dedicated compute nodes (Strix `192.168.1.206`).
2. **Cargo Budgeting & Sequential Tests**:
   - Compilation is budgeted to `cargo check -j 4`.
   - All test suites run sequentially with `-- --test-threads=1` and enforce explicit device buffer teardown upon completion.

---

## 8. Autoresearch Frozen Evaluation Contract

1. **Gate Immutability**:
   - Ground-truth evaluation scripts (`verify_cmd`, `bench.sh`) are immutable. Any candidate diff modifying frozen gate files is rejected as tampering.
2. **Append-Only Experiment Ledger**:
   - Every candidate run atomically records its metadata, diff hash, metric, and keep/discard verdict into `results.tsv`.
