# GKH Evolutionary Self-Refining Meta-Agent Architecture
## Specification & Implementation Plan

---

### 1. Executive Summary & Goals

Current evaluation demonstrates that when a weak, quantized local model (Ornith / Qwen3.6-35B-A3B) is placed in an unconstrained linear multi-turn session, it experiences **loss-averse hesitation loops** and **context degradation**.

By synthesizing mechanisms from:
1. `/home/feanor/Projects/darwinian_evolver` (`LearningLog`, `LearningLogView`, `PopulationSampling`)
2. `/home/feanor/Projects/openevolve` (`NoveltyJudge`, `EvolutionTrace`, stagnation filters)
3. `/home/feanor/Projects/atheneum` (Episodic Graph, Decision chains, Task tracking)

We transition GKH from a single linear prompt loop into a **Two-Tier Evolutionary Problem Solver**:
- **Tier 1 (Supervisor Meta-Agent)**: Navigates Atheneum knowledge & past run logs, plans short episodes, samples parent lineage, evaluates worker outcomes, and synthesizes reusable skills.
- **Tier 2 (Worker Subagent)**: Executes clean-context, single-phase episodes (Orient -> Reproduce -> Patch -> Verify) within strict token and turn bounds (3-4 turns max).

---

### 2. Architecture Diagram

```mermaid
flowchart TD
    Task[Benchmark Problem Statement] --> Supervisor[Supervisor Meta-Agent]

    subgraph Memory & Knowledge Layer
        Atheneum[(Atheneum SQLite Graph)]
        LogStore[(GKH SQLite FTS5 Run Logs)]
        LearningLog[(Evolutionary Lineage & Fitness DB)]
    end

    Supervisor <-->|Task-Conditioned Search & Graph Walk| Memory
    Supervisor -->|1. Generate Episode Brief & Invariants| Worker[Worker Subagent]

    subgraph Worker Episode (Clean Context <= 4k tokens)
        Phase1[1. Orient & AST Context (k.context)]
        Phase2[2. Reproduce (k.exec)]
        Phase3[3. Patch & Test (k.patch + k.verify)]
        Phase1 --> Phase2 --> Phase3
    end

    Worker -->|2. Emit Execution Trace & Diff| PostMortem[Post-Mortem Analyzer]

    PostMortem --> Novelty{Novelty & Fitness Check}
    Novelty -->|Tests Pass (Fitness=1.0)| Success[Record Success + Synthesize Skill (k.learn_skill)]
    Novelty -->|Tests Fail (Fitness < 1.0)| Failure[Record Failure Pattern + Anti-Invariants]

    Success --> LearningLog
    Failure --> LearningLog
    Success --> Atheneum
    Failure --> Atheneum

    PostMortem -->|3. Mutate Strategy & Seed Next Episode| Supervisor
```

---

### 3. Core Modules & Component Responsibilities

#### Module 1: `EvolutionaryLog` & `LogStore` (`src/grounded_kernel/evolution/learning_log.py`)
- **Lineage Tree**: Stores each episode attempt as an `Organism` node with `id`, `parent_id`, `task_id`, `strategy_summary`, `patch_diff`, `reproduction_code`, and `fitness_score`.
- **Fitness Scoring Function**:
  $$\text{Fitness} = 0.3 \times \mathbb{I}(\text{Repro Succeeded}) + 0.3 \times \mathbb{I}(\text{Patch Applied}) + 0.4 \times \frac{\text{Passed Tests}}{\text{Total Tests}}$$
- **`LearningLogView`**: Dynamically renders a prompt section capped at 1500 characters (~375 tokens estimated, not measured with a real tokenizer), providing:
  - `[TOP 2 PARENT SUCCESSES & REPRO SCRIPTS]`
  - `[KNOWN FATAL DEAD ENDS TO AVOID]`

#### Module 2: `NoveltyJudge` (`src/grounded_kernel/evolution/novelty.py`)
- Text similarity evaluator (`difflib.SequenceMatcher` on raw diff text; not AST-based) (from `openevolve`).
- Rejects candidate patches that are >= 90% identical to previously failed attempts before running expensive tests.

#### Module 3: `SupervisorMetaAgent` (`src/grounded_kernel/evolution/supervisor.py`)
- **Pre-Episode Planning**:
  1. Calls `LogStore.search_traces(task_id)` and `atheneum.query(domain)`.
  2. Synthesizes a high-leverage worker prompt with pre-packed AST targets and reproduction hints.
- **Episode Dispatch**:
  - Runs a constrained 3-4 turn worker subagent with `RepeatToolReminder` and naked-def interceptors.
- **Post-Mortem Reflection**:
  - Analyzes the worker's execution trace.
  - If tests pass -> registers solution and persists a new skill via `k.learn_skill`.
  - If tests fail -> generates reflection notes and mutates the strategy for Episode N+1.

---

### 4. Step-by-Step Implementation Roadmap

| Step | File | Task Description | Verification Gate |
|---|---|---|---|
| **Step 1** | `src/grounded_kernel/evolution/learning_log.py` | Port `LearningLog`, `Organism`, and `LearningLogView` from `darwinian_evolver` with SQLite persistence. | Unit tests in `tests/test_evolution.py` |
| **Step 2** | `src/grounded_kernel/evolution/novelty.py` | Implement AST-based patch novelty & similarity checker from `openevolve`. | Unit tests for similarity rejection |
| **Step 3** | `src/grounded_kernel/evolution/log_store.py` | Build SQLite FTS5 trace store for past run logs, reproduction scripts, and diffs. | FTS query tests |
| **Step 4** | `src/grounded_kernel/evolution/supervisor.py` | Construct the Meta-Agent supervisor loop that orchestrates worker subagent episodes. | Mock multi-episode test |
| **Step 5** | `src/grounded_kernel/swebench_batch_eval.py` | Wire `SupervisorMetaAgent` into the batch evaluator and test on `sympy__sympy-13031` and `sympy__sympy-12419`. | Real SWE-bench verification run |
