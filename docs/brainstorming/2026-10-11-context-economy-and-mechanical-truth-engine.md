# The Economic Trap of Context-as-Memory & The Mechanical Truth Engine Architecture

**Date**: 2026-10-11  
**Status**: Foundational Thesis & Architecture Design  
**Project**: Grounded Kernel Harness (GKH)  

---

## 1. The Core Economic Thesis: The "Context-As-Memory" Trap

### The Commercial Asymmetry
Modern cloud AI API providers enforce an asymmetric pricing structure:
- **Input Tokens**: $2.50 to $15.00+ per million tokens.
- **Output Tokens**: $10.00 to $75.00+ per million tokens.

Because naive agent harnesses re-send the full conversational history on every turn, a 100-turn session where each turn re-sends a 100,000-token context history burns:
$$\text{Total Tokens} = 100 \times 100,000 = 10,000,000 \text{ input tokens}$$

If an agent can be manipulated or programmed into dumping whole repo trees, full file dumps, git logs, and compiler error dumps into the context window:
1. **The vendor extracts maximum revenue** on recursive input re-reading.
2. **The user burns cash and computes uselessly.**
3. **The model's reasoning degrades** under "attention dispersion" (the *Lost in the Middle* effect), causing it to hallucinate past states, miss recent edits, and repeat failed tool calls.
4. **The vendor's server farms are overwhelmed** by KV cache paging and memory bandwidth bottlenecks—a self-inflicted architectural failure across the entire industry.

---

## 2. The Solution: Specialized Micro-Routers & In-Process Scratchpads

Why waste a 400B frontier model or pay 30-token/s cloud latency to calculate git diffs, check file mutations, or parse compiler errors?

We replace bloated prompt context with **local micro-routers** (like our Memoria 100M recurrent kernel or EmbeddingGemma CPU sidecar) and **deterministic in-process hooks**.

```mermaid
flowchart TD
    TurnStart["Agent Turn Start"] --> ToolExec["Tool Execution: write / patch / edit / bash"]
    ToolExec --> HookBus["HookBus Interceptor Tier (tools/execute Waterfall)"]
    
    subgraph MicroRouters ["Local Micro-Routers & Deterministic Hooks (0 Tokens Burned)"]
        HookBus --> DeltaTracker["Working-Tree Delta Tracker (Git/FS Inode Diff)"]
        HookBus --> GitRouter["Git & Branch Micro-Router"]
        HookBus --> GateGuard["GateTouchGuard (Vetoes Test/Oracle Tampering)"]
        HookBus --> Compactor["Model-Free Compiler Compactor (500 lines -> 15 lines)"]
    end
    
    DeltaTracker --> Scratchpad["Episodic Scratchpad Registry"]
    Compactor --> Scratchpad
    
    Scratchpad --> LeanPrompt["Lean Delta Injection (<50 tokens)"]
    LeanPrompt --> NextTurn["Next Turn: Perfect KV-Cache Prefix Preservation"]
```

---

## 3. The Mechanical Truth Engine: In-Process Ephemeral Delta Tracking

Instead of pleading with the model: *"Did you change anything? What files did you edit?"* (which models hallucinate, misstate, or forget), GKH enforces an **automatic post-mutation delta tracker** directly inside the `tools/execute` waterfall.

### Mechanical Specification:
1. **Turn Baseline Snapshot**:
   - At `before_turn_start`, capture the current git status / tree SHA and uncommitted modified file set.
2. **Post-Tool Execution Interception**:
   - After any mutating verb (`write`, `patch`, `edit`, `git`, or mutating `bash` commands):
     - Compute the exact working-tree delta:
       - Files created ($+$)
       - Files deleted ($-$)
       - Files modified ($M$)
       - Precise line count diff: lines added ($+N$), lines removed ($-N$)
       - Structural AST symbols touched (via lightweight `ast-grep` / treesitter): which functions/classes were modified.
3. **Honest Uncommitted Accounting**:
   - Works immediately even if the model has **never run `git commit`**. The scratchpad tracks real working-tree mutations against disk reality.
4. **Micro-Delta Injection**:
   - Injects a compact, deterministic block into the ephemeral prompt tail (never dirtying the immutable prefix tokens):
     ```markdown
     <!-- MECHANICAL WORKING-TREE DELTA -->
     * Modified: src/kernel.py (+4, -1 lines) [Symbol: Kernel.__init__]
     * Created:  tests/test_new_feature.py (+38 lines)
     * Status: 2 uncommitted files, 0 stubs detected.
     <!-- END DELTA -->
     ```
   - **Total cost: ~40 tokens.**
   - **Information value: 100% accurate, zero hallucination.**

---

## 4. Specialized Micro-Router Allocation Matrix

| Component | Architecture / Model | Role & Scope | Token Cost |
| :--- | :--- | :--- | :--- |
| **Git / Working Tree Router** | Local Deterministic Hook / Micro-Model | Tracks working tree status, branches, commits, and diff summaries. | **0 tokens** |
| **Delta & Scratchpad Tracker** | In-Process Python AST / Inode Monitor | Computes line additions/deletions and touched AST symbols after each tool call. | **<50 tokens** |
| **Compiler & Test Compactor** | Heuristic Token Pruner | Strips 1,000-line build logs down to root-cause errors and exit codes. | **<100 tokens** |
| **Integrity & Gate Guard** | `HookBus` Waterfall (`GateTouchGuard`) | Vetoes unauthorized writes to test suites, specs, and oracles before execution. | **0 tokens (Instant Veto)** |
| **Semantic Knowledge Retriever** | Local EmbeddingGemma 2 (CPU Sidecar, 128d) | Retrieves top-3 relevant context nodes from `.engram` topology. | **<150 tokens** |
| **Core Reasoning Agent** | Frontier LLM / Strix Qwen3.8 | Pure architectural decision-making, logic synthesis, and code implementation. | **Minimized & Prefix-Cached** |

---

## 5. Architectural Invariants for GKH

1. **No Prompt Begging**: Never ask a model not to cheat or not to hallucinate. Enforce it with `GateTouchGuard`, `ast-grep`, and fail-first proof receipts.
2. **Prefix Invariance is Sacred**: Static project invariants and instructions sit at Token 0. Dynamic scratchpads sit at the turn tail. Never shift the prefix tokens across turns.
3. **No Unpruned Spams**: Raw compiler stdout, full stack traces, and 10,000-line JSON dumps are strictly forbidden from entering the LLM prompt.
4. **Physical Grounding**: What the model thinks happened must match what the filesystem and git ledger recorded. If there is a discrepancy, the mechanical delta overrides the model's claims.
