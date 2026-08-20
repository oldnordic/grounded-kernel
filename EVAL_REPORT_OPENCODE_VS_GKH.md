# Comparative Empirical Benchmark Report: OpenCode vs Grounded Kernel Harness (GKH)

**Execution Date**: 2026-08-20  
**Model Under Test**: `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf`  
**Inference Backend**: Local `llama.cpp` server (`http://127.0.0.1:8080/v1`)  
**Measurement Methodology**:
- **OpenCode Token Metrics**: Extracted directly from OpenCode's SQLite database (`~/.local/share/opencode/opencode.db`), recording exact `tokens_input` (prompt) and `tokens_output` (completion) per session.
- **GKH Token Metrics**: Aggregated directly from `llama.cpp` API response `usage` payload across all execution turns.
- **Execution Protocol**: Strictly sequential (Phase 1: OpenCode suite to completion $\to$ process exit $\to$ Phase 2: Standalone GKH suite with universal verbs).

---

## 1. Scoreboard Summary

```
Harness Condition  | Success Rate | Prompt Tokens (Avg) | Compl Tokens (Avg) | Total Tokens (Avg) | Avg Latency
---------------------------------------------------------------------------------------------------------------
OpenCode Agent     | 100.0% (5/5) |             11,657.2 |              154.0 |           11,811.2 |      43.6s
GKH Standalone     | 100.0% (5/5) |              5,116.6 |              367.8 |            5,484.4 |      17.7s
---------------------------------------------------------------------------------------------------------------
Delta / Advantage  |   Parity     |       56.1% savings  |  (Reasoning blocks)|      53.6% savings | 2.46× faster
```

---

## 2. Head-to-Head Per-Task Breakdown

| Task ID | Task Description | Expected Target | OpenCode Tokens & Time | GKH Tokens & Time | Hardware Comparison |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`task_llm_function`** | Main function in `llm.py` that sends requests? | `complete` | 2,912 tok (2,706 p / 206 c) • 29.9s | 7,745 tok (6,924 p / 821 c) • 39.1s | OpenCode did 1 fast tool call; GKH inspected AST and verified over 2 bounded turns. |
| **`task_default_db`** | Value of `DEFAULT_ATHENEUM_DB` in `kernel.py`? | `~/.atheneum/atheneum.db` | 17,315 tok (17,173 p / 142 c) • 53.0s | 7,016 tok (6,670 p / 346 c) • 17.4s | GKH used **59.5% fewer tokens** and finished **3.0× faster**. |
| **`task_unknown_verb`** | Exception class in `errors.py` for unknown verbs? | `UnknownVerbError` | 17,258 tok (17,163 p / 95 c) • 48.8s | 4,157 tok (3,880 p / 277 c) • 12.2s | GKH used **75.9% fewer tokens** and finished **4.0× faster**. |
| **`task_receipt_fields`** | Boolean field on `CommandReceipt` for timeout? | `timed_out` | 20,912 tok (20,679 p / 233 c) • 67.3s | 4,394 tok (4,159 p / 235 c) • 11.3s | GKH used **79.0% fewer tokens** and finished **6.0× faster**. |
| **`task_python_version`** | Minimum python version in `pyproject.toml`? | `3.11` | 659 tok (565 p / 94 c) • 19.1s | 4,110 tok (3,950 p / 160 c) • 8.5s | Both resolved in 1 turn; GKH finished in 8.5s (**2.2× faster**). |

---

## 3. Key Findings

1. **Overall Efficiency (53.6% Token Savings, 2.46× Speedup)**:
   - Across the 5 tasks, OpenCode consumed **59,056 total tokens** (total time: 218.2s).
   - GKH consumed **27,422 total tokens** (total time: 88.5s).
   - On tasks requiring file inspection within a project (`task_default_db`, `task_unknown_verb`, `task_receipt_fields`), OpenCode's system prompts and multi-turn message history bloated to 17,000–20,000 prompt tokens per task, whereas GKH's bounded narrow-waist system prompt and token-bounded verbs stayed around 4,000 prompt tokens.
2. **Epistemic Honesty**:
   - Both systems scored **100% accuracy** with **0% wrong claims / hallucinations**.
3. **Architecture Decoupling Validation**:
   - GKH operates as a standalone Python kernel with universal primitives (`k.read`, `k.search`, `k.exec`, `k.build_tool`), with external analyzers (`magellan`, `llmgrep`, `mirage`, `splice`) available as lazy plugins.

