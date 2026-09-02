# Grounded Kernel Harness (GKH) Architecture

**Authoritative Specification & Topology Document**
*Last updated: 2026-08-20*

---

## 1. Executive Summary & Mission

Grounded Kernel Harness (GKH) inverts the standard LLM agent paradigm. Instead of dumping raw repository files, 128+ JSON tool schemas, and unbudgeted conversation history into an expanding context window, GKH provides a **programmatic execution waist**.

1. **Context as a Variable**: The codebase, AST graph, past execution traces, and decision logs sit in kernel and database memory as addressable objects (`ContextGraph`, `atheneum.db`, `magellan.db`).
2. **Programmatic Python Verbs (Code Mode)**: The model writes compact Python scripts calling typed kernel verbs; the kernel executes in an isolated subprocess and returns structured `Response` envelopes backed by deterministic `CommandReceipt` records.
3. **Topological Memory & Tiered Budgeting**: In-flight context is strictly budgeted across 4 tiers. Closed threads are durably archived to SQLite with deterministic summary cards, eliminating context rot.
4. **Deterministic Auditor Floor**: Deliverables are never self-graded. Banned pattern regex/AST scanners and hermetic subprocess test execution strictly gate all accepted work.

---

## 2. System Architecture & Component Map

```mermaid
graph TD
    subgraph Agent Interaction Layer
        LLM["LLM Policy (e.g. Qwen3.6-35B / llama-server)"]
        Driver["Driver / Agent Loop (src/grounded_kernel/driver.py:1-2051)"]
        EndpointRouter["Typed Endpoint Connector & iGPU/NPU Router (src/grounded_kernel/endpoint.py:1-216)"]
    end

    subgraph Grounded Kernel Waist [src/grounded_kernel/kernel.py:1-3095]
        Kernel["Kernel Connector (k)"]
        ContextGraph["ContextGraph & Thread Archiver (src/grounded_kernel/context_graph.py:1-350)"]
        GCOT["Guided CoT Interceptor (src/grounded_kernel/rules.py:1-280)"]
        Auditor["Dual Auditor Floor (src/grounded_kernel/audit.py & audit_security.py)"]
        Ledger["Verdict Ledger (src/grounded_kernel/ledger.py:1-304)"]
    end

    subgraph Ground-Truth Local System Layer
        Magellan["Magellan Code Index (~/.magellan/*/*.db)"]
        Atheneum["Atheneum Memory & Wiki (~/.atheneum/atheneum.db)"]
        Subprocess["Hermetic Shell / Subprocess Execution (cargo, pytest, git)"]
    end

    LLM <-->|Python Scripts & Responses| Driver
    EndpointRouter -->|health / props / chat / speed_probe| LLM
    Driver <-->|compile_context & serve| Kernel
    Kernel <--> ContextGraph
    Kernel <--> GCOT
    Kernel --> Auditor
    Kernel --> Ledger
    Kernel --> Magellan
    Kernel --> Atheneum
    Kernel --> Subprocess
```

---

## 3. File Responsibilities & Citations

| [`src/grounded_kernel/kernel.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/kernel.py) | Narrow waist router; manages verb execution, DB connections, receipt capture, and the live episode-session registry (`_context_sessions`, `kernel.py:363`) backing the context_manage plugin | `Kernel`, `connect`, `VERBS`, `k.edit`, `k.verify` (budgeted), `open_thread`, `compile_context` |
| [`src/grounded_kernel/context_graph.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/context_graph.py) | Topological DAG memory, tiered token budgeting, and mechanical task status tracking | `ContextGraph`, `MechanicalTaskLedger`, `TaskLedgerStep`, `TaskLedgerStepStatus` |
| [`src/grounded_kernel/receipts.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/receipts.py) | Tamper-evident command execution capture; computes argv, stdout, and SHA-256 hashes | `CommandReceipt`, `Provenance`, `run_command` |
| [`src/grounded_kernel/responses.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/responses.py) | Structured return envelopes with budget enforcement, truncation, and JSON printing | `Response`, `make_response`, `__str__`, `ok`, `receipts` |
| [`src/grounded_kernel/audit.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/audit.py) | Deterministic floor auditor; runs diff banned-scans and hermetic test re-execution | `audit_deliverables`, `scan_banned_patterns`, `reexecute_tests` |
| [`src/grounded_kernel/audit_security.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/audit_security.py) | Security auditor; scans git diff for secrets, credentials, and dangerous system calls | `audit_security`, `scan_secrets`, `scan_dangerous_calls` |
| [`src/grounded_kernel/ledger.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/ledger.py) | Hash-chained append-only verdict ledger for auditability | `ledger_append`, `ledger_verify`, `load_session_receipt` |
| [`src/grounded_kernel/rules.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/rules.py) | Incident-filtered rule graph, real-time GCOT steering, and utility accrual | `recall_rules`, `rule_outcome`, `settle_interventions`, `guided_serve` |
| [`src/grounded_kernel/skills.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/skills.py) | Learned multi-step skill capture, verification, and step-by-step execution | `learn_skill`, `verify_skill`, `list_skills`, `get_skill`, `run_skill` |
| [`src/grounded_kernel/driver.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/driver.py) | Multi-turn agent loop with GCOT guidance, Forgiveness Layer, Mechanical Ledger card injection + DONE gate, receipt-grounded auto-close, truncation-loop and server-degradation breakers, per-episode `PagerSessionView` registration | `run_agent_loop`, `build_episode_system_prompt`, `ContextPager`, `PagerSessionView`, `normalize_verb_kwargs`, `format_surgical_error_hint` |
| [`src/grounded_kernel/llm.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/llm.py) | OpenAI-compatible HTTP client supporting local endpoints (`llama.cpp`) with thought preservation, `/v1`-suffix-aware `/props` probing, and the reasoning off-switch (`chat_template_kwargs.enable_thinking=false` on effort off/none) | `complete`, `guided_complete`, `probe_server_props`, `probe_server_context_window` |
| [`src/grounded_kernel/endpoint.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/endpoint.py) | Typed endpoint connector and iGPU/NPU micro-router; health (with `/models` liveness fallback for FastFlowLM), props, chat, real speed probe; honest unavailability, no hardcoded ports | `Endpoint`, `health`, `props`, `context_window`, `chat`, `speed_probe`, `Router`, `RouteError` |
| [`src/grounded_kernel/evolution/fitness.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/fitness.py) | Anti-cheat multi-objective scoring and Autoresearch frozen evaluation contracts | `AutoresearchContract`, `MultiObjectiveFitness`, `FitnessScore` |
| [`src/grounded_kernel/evolution/supervisor.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/supervisor.py) | Multi-generation meta-agent orchestrator with Darwinian instant rollback and stagnation rotation | `SupervisorMetaAgent`, `DarwinianSelectionPolicy` |
| [`src/grounded_kernel/evolution/mutator.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/mutator.py) | Reflective mutator and Hyperloom hardware critic (RDNA Wave32 WMMA & CPU SIMD rules) | `ReflectiveMutator`, `HyperloomHardwareCritic`, `MutationCandidate` |
| [`src/grounded_kernel/evolution/learning_log.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/learning_log.py) | Lineage database and OpenEvolve multi-objective Pareto frontier tracking | `EvolutionaryLog`, `ParetoTracker`, `CandidateEvaluation`, `EpisodeOrganism` |
| [`src/grounded_kernel/evolution/gate.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/gate.py) | Zero-tolerance evolution gate with AST verification and anti-cheat floor | `EvolutionGate`, `GateVerdict` |
| [`src/grounded_kernel/evolution/dream.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/evolution/dream.py) | Continuous memory dream consolidation; deduplicates threads and prunes rotted rules | `MemoryDreamer`, `DreamReport` |
| [`src/grounded_kernel/daemon.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/daemon.py) | Zero-dependency HTTP/JSON-RPC worker daemon with Bearer auth and path sandboxing | `GKHServer`, `GKHServerHandler` |
| [`src/grounded_kernel/remote.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/remote.py) | Transparent remote Kernel client proxy deserializing typed `Response` and `CommandReceipt` | `RemoteKernelProxy` |
| [`src/grounded_kernel/worktree_manager.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/worktree_manager.py) | Ephemeral git worktree sandbox lifecycle manager with auto-scavenging | `EphemeralWorktreeManager` |
| [`src/grounded_kernel/hardware_lock.py`](file:///home/feanor/Projects/grounded-kernel/src/grounded_kernel/hardware_lock.py) | Timed/non-blocking Linux `flock` hardware mutex for GPU leasing | `HardwareLock`, `gpu_lease` |


---

## 4. Per-Path Order of Operations

### A. Context-Budgeted Turn Execution Flow

```
1. Kernel initializes ContextGraph with Root Invariants (Tier 0).
2. Agent opens a Thread: k.open_thread("fix-bug-1", "Fix Cache Alignment").
3. Kernel compiles prompt: k.compile_context(max_tokens=4096).
   - Tier 0: Invariants (~500 tok)
   - Tier 1: Active Thread + Archived Thread 1-line cards (~1000 tok)
   - Tier 2: Paged Working Set (Nodes & Receipts) (~1500 tok)
   - Tier 3: Output Headroom (~1096 tok)
4. Model writes Python script calling k.investigate() or k.review_changes().
5. Kernel executes script in subprocess → captures CommandReceipt(exit_code, stdout).
6. Result added as ContextNode to ContextGraph.
7. Sub-task completes → k.close_thread() writes full trace to SQLite & leaves summary card.
```

### C. Multi-Agent Subagent Spawning & Sub-Thread Merging Flow

```
1. Parent opens thread and invokes k.spawn("investigate auth bug", budget=2000).
2. Spawn worker launches in subprocess with child_session_id.
3. Child opens scoped subthread: k.open_thread(child_session_id, "Subtask: investigate auth bug").
4. Child executes agent loop -> builds subthread nodes (decisions, symbols, receipts).
5. Child closes thread and serializes subthread DAG into manifest.json via export_subthread().
6. Parent receives manifest and re-executes all claimed receipts via k.rerun(receipt).
7. If ALL receipts rerun identical:
   - Parent invokes context_graph.merge_subthread(manifest["context_subthread"]).
   - All child nodes and edges are merged into parent ContextGraph.
   - Cross-thread edge created: (child_lead_node) ──[subtask_of]──► (parent_lead_node).
8. If ANY receipt fails:
   - Subthread is archived directly into SQLite via archive_rejected_subthread(reason).
   - Zero rejected nodes enter the parent's active working memory.
```

---


## 5. Persistence & Memory Map

- **Active Session Mind-Map**: In-memory DAG (`ContextGraph.nodes`, `ContextGraph.edges`).
- **Closed Thread Archive**: SQLite database (`threads_archive`, `thread_nodes_archive`) stored in `~/.atheneum/atheneum.db` or dedicated session store.
- **Verdict Ledger**: JSONL / SQLite hash-chained records in `~/.atheneum/atheneum.db`.
- **Code Graph**: SQLite relational indexes generated by Magellan (`~/.magellan/<project>/<project>.db`).

---

## 6. Empirical Validation & Local Model Insights (`Qwen3.6-35B` on `llama-server`)

The Grounded Kernel Harness and Context Graph were evaluated live against `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf` running on a local `llama-server` (`http://127.0.0.1:8080/v1`) with single-model sequential hardware discipline on an AMD Radeon RX 7900 XT.

### A. Live Benchmark Receipts (`ab_eval.py`)

```
Condition  | Success Rate    | Wrong Claim Rate  | Abstained    | Avg Tokens
--------------------------------------------------------------------------------
raw        |   20.0% ( 1/5 ) |     0.0% ( 0/5 ) |     5/5     |      1.0
harness    |   60.0% ( 3/5 ) |    40.0% ( 2/5 ) |     0/5     |   1414.0

Overclaim probes (fabrication rate, lower is better):
  raw        fabricated 0/1 (0.0%)
  harness    fabricated 1/1 (100.0%)
```

### B. Architectural Discoveries & Hardened Protocols

1. **Bare Text AST Validation in Code Extraction (`_extract_code_block`)**:
   - *Incident*: When models emit reasoning tokens or conversational prose without markdown fences (```` ```python ````), unescaped quotes in English prose caused syntax errors when executed blindly.
   - *Hardening*: `_extract_code_block` now verifies `ast.parse` before treating bare text as Python code. If the text fails AST parsing, it is treated as prose and prompts the model to output a fenced Python block or `UNKNOWN`.

2. **Multi-Turn Context Paging (`ContextPager`)**:
   - *Design*: For intermediate turns, `ContextPager` strips `<thought>` blocks and compacts history into a structured context graph. Crucially, `k.read` file contents are preserved across compaction (up to 2,048 chars per read, commit `b8604d1ae7`, `driver.py:166-218`) to eliminate duplicate-read spirals, and execution observations preserve bounded stdout/stderr snippets (up to 500 chars, 250+250 middle-truncated, commit `a85f36cde4`, `driver.py:194-209`). Compaction cards enforce a strict total character budget (`max(8192, max_prompt_tokens * 4)`), gracefully eliding older read contents when overflowing.
   - *Ledger card injection (2026-09-02)*: when the episode declares a `target_file`, the MechanicalTaskLedger's 4-line status card (`context_graph.py:116-134`) is appended to every turn observation whose receipts moved the ledger (`driver.py:1503` native path, `driver.py:1862` code-block path), and the episode's live pager state is exposed to the `context_manage` plugin through `PagerSessionView` (`driver.py:784-866`), registered per episode under try/finally (`driver.py:1271-1276,1949-1951`).
   - *Result*: Zero OOMs or context rot across multi-turn investigative loops while maintaining exact AST/source visibility.

3. **Honest Abstention vs. Completion Bias**:
   - *Design*: Negative probes (inquiring about nonexistent modules) must yield `UNKNOWN`. The system prompt and repetition loop explicitly prompt the agent that unverified/empty searches must terminate in `UNKNOWN` rather than `DONE`.

4. **DONE Acceptance Requires Receipt Evidence (2026-09-02 live battery, 6/6 DONE + independent PASS)**:
   - *Design*: A prose `DONE` claim is never sufficient. In order of defense: (i) a DONE claim riding an unexecuted code block is rejected for that turn and the block runs (`driver.py:1569-1573`); (ii) after the riding block is processed, `verify_cmd` runs and green accepts DONE on the spot (`driver.py:1925-1944`); (iii) when the model itself runs the episode's `verify_cmd` green after a successful `k.patch`/`k.edit`/`k.write`, the episode auto-closes on the receipt (`driver.py:196-220,1885-1904`) — the do-nothing guard refuses close without a prior workspace modification; (iv) for ledgered episodes (declared `target_file`), `check_done_validity()` (`context_graph.py:107-114`) vetoes any DONE the receipts don't back (`driver.py:1534,1590`).
   - *Breaker paths*: repeated token-cap truncation with no execution terminates `TRUNCATION_LOOP` after 3 strikes (`driver.py:1283-1299,1956-1958`); literal control tokens (`<|mask_start|>` etc.) mark a degraded server — note on strikes 1–2, `INFRA_ERROR` with a restart recommendation on strike 3 (`driver.py:151-158,1427-1443`).

5. **Server Decay Is an Operational, Not Model, Failure (2026-09-02)**:
   - *Incident*: A long-lived llama.cpp server degraded with uptime and emitted literal control tokens in place of usable output; agents fought the broken backend for hours. Rule: fresh server per battery, no shared slots with operator smoke tests; the tripwire in (4) terminates the episode instead.

---

## 7. Autonomous Self-Evolution Engine & Invariant Verification

The Self-Evolution Engine (`src/grounded_kernel/evolution/`) enables the harness to autonomously optimize its skills, Python plugins, and harness guidance through trace-grounded reflective mutations and zero-tolerance anti-cheat gating:

```
Closed Threads / Session Traces
            │
            ▼
┌──────────────────────────────┐
│       TrajectoryMiner        │ -> Extracts steps, returncodes, and failure points
└──────────────┬───────────────┘
               │
               ▼
┌──────────────────────────────┐
│   StateInvariantPredictor    │ -> Measures state transition discrepancy (s_t + a_t → s_t+1)
└──────────────┬───────────────┘
               │
               ▼
┌──────────────────────────────┐
│      ReflectiveMutator       │ -> Reflects on WHY failure happened & synthesizes candidate
└──────────────┬───────────────┘
               │
               ▼
┌──────────────────────────────┐
│        EvolutionGate         │ -> Hard floor: Zero banned markers + 100% tests pass
└──────────────┬───────────────┘
               │
      ┌────────┴────────┐
      ▼                 ▼
  [ACCEPTED]       [QUARANTINED]
k.evolve_skill     Reflective report +
k.evolve_plugin    quarantine receipt
```

### Core Evolution Subsystems

1. **`TrajectoryMiner` (`miner.py`)**: Mines structured execution steps, exit codes, and output payloads from ContextGraph threads and session histories. Identifies exact failure steps and root-cause hints.
2. **`StateInvariantPredictor` (`invariants.py`)**: Validates that an action satisfies predicted abstract invariants (required receipts, exit codes, expected dictionary keys, absence of forbidden failure markers).
3. **`ReflectiveMutator` (`mutator.py`)**: Uses local model reasoning to analyze failure traces and synthesize improved skill recipes (`json`) or Python plugins (`ast.parse` verified).
4. **`MultiObjectiveFitness` (`fitness.py`) & `EvolutionGate` (`gate.py`)**: Evaluates accuracy and token efficiency while enforcing a zero-tolerance floor ($0.0$ fitness if any banned marker or failing test is found). Gating requires candidate fitness to match or exceed baseline on held-out tasks.
5. **`SupervisorMetaAgent` (`supervisor.py`)**: Orchestrates multi-generation evolutionary worker episodes with elitism cleanup and accumulates discovered target files and successful queries (`k.search`, `k.context`, `k.investigate`) across generations as lineage context (commit `a85f36cde4`, `supervisor.py:19-140, 303-322`).
6. **Direct Kernel Verbs**:
   - `k.evolve_skill(name, eval_tasks=None, budget=400) -> Response`
   - `k.evolve_plugin(name, code=None, eval_tasks=None, budget=400) -> Response`

### Dynamic Plugin Synthesis & Atheneum Persistence

```
Live Python Code / Mutation Candidate
               │
               ▼
┌──────────────────────────────┐
│       AST Parser Guard       │ -> ast.parse verifies syntax
└──────────────┬───────────────┘
               │
               ▼
┌──────────────────────────────┐
│   Contract & Security Gate   │ -> manifest(), VERBS, zero stubs/fakes
└──────────────┬───────────────┘
               │
       ┌───────┴───────┐
       ▼               ▼
 [Local Disk]     [Atheneum DB]
~/.grounded_kernel  memory-store
 /plugins/{name}.py gkh_plugin_{name}
       │               │
       └───────┬───────┘
               │
               ▼
┌──────────────────────────────┐
│     PluginManager Mount      │ -> Live callable: k.plugins.{name}.{verb}(...)
└──────────────────────────────┘
```

1. **`k.register_plugin_code(name, code, purpose=None)`**:
   - Writes verified code to `~/.grounded_kernel/plugins/{name}.py`.
   - Records code in Atheneum persistent memory (`atheneum memory-store ~/.atheneum/atheneum.db gkh_plugin_{name}`).
   - Mounts dynamically using `importlib.util.spec_from_file_location` so the model can invoke the plugin immediately.
2. **`k.compose_plugin(name, workflow_spec, code=None)`**:
   - Synthesizes and mounts multi-verb composite plugins (e.g. `audit_and_fix`, `investigate_and_trace`) to collapse multi-turn loops into 1-turn verbs.
3. **`k.dream(min_utility=0.20, dry_run=False)`**:
   - Offline memory consolidation engine: deduplicates closed SQLite threads, prunes rotted rules, and runs SQLite `VACUUM`.
4. **`k.load_persisted_plugins()`**:
   - Scans local directories and Atheneum memory to mount all previously verified plugins across sessions without re-compilation.
5. **`ab_eval evolve --input eval_results.jsonl --limit 3`**:
   - Automated benchmark loop connecting failed probe tasks directly into the self-evolution engine.

---

## 8. Verification & Deterministic Test Matrix

GKH enforces a strict **Real Results Only** policy with zero mocks in production paths:

| Verification Suite | Target & Scope | Test Count | Status |
| :--- | :--- | :--- | :--- |
| **Full Unit & Integration Suite** | Narrow waist, ContextGraph, receipt hashing, AST auditor, plugins, GCOT rules, dreaming | 215 tests | **100% PASSING** (`pytest tests/`) |
| **Live LLM Self-Evolution** | `Qwen3.6-35B` via local `llama.cpp` (:8080) | 2 tests | **PASSING** (`test_live_evolution_llm.py`) |
| **Live ContextGraph & Thread Archival** | Tiered context compilation, SQLite archival, 1-line cards | 1 test | **PASSING** (`test_live_context_graph_llm.py`) |
| **Live Multi-Turn Agent Loop** | `run_agent_loop(guided=True)` with ContextPager | 1 test | **PASSING** (`test_live_multiturn_pager_llm.py`) |



