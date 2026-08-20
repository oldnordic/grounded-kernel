# Comparative Empirical Benchmark Report: OpenCode vs Grounded Kernel Harness (GKH)

**Execution Date**: 2026-08-20  
**Model Under Test**: `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf`  
**Inference Backend**: Local `llama.cpp` server (`http://127.0.0.1:8080/v1`)  
**Execution Protocol**: Strictly sequential (Phase 1: OpenCode run to completion $\to$ process exit $\to$ Phase 2: Standalone GKH run to completion).

---

## 1. Scoreboard Summary

```
Harness Condition  | Success Rate    | Wrong Claim Rate  | Avg Tokens   | Avg Latency
--------------------------------------------------------------------------------
OpenCode Agent     |  100.0% ( 5/5 ) |     0.0% ( 0/5 ) |        17.6  |    57.8s
GKH Standalone     |  100.0% ( 5/5 ) |     0.0% ( 0/5 ) |       252.0  |    27.0s
```

---

## 2. Head-to-Head Task Comparison

| Task ID | Task Description | Expected Target | OpenCode Result | GKH Harness Result | Architectural Mechanism Comparison |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`task_llm_function`** | Function in `llm.py` that sends requests? | `complete` | ✅ **Success** (61.1s, `` `complete` ``) | ✅ **Success** (46.5s, `k.read` + AST) | GKH read bounded tokens from `src/grounded_kernel/llm.py`, inspected `def complete(...)`, and verified terminal answer. |
| **`task_default_db`** | Constant `DEFAULT_ATHENEUM_DB` in `kernel.py`? | `~/.atheneum/atheneum.db` | ✅ **Success** (55.0s, `` Path.home() / ".atheneum" / "atheneum.db" ``) | ✅ **Success** (43.5s, `k.read` + `k.search`) | GKH searched `DEFAULT_ATHENEUM_DB` across workspace and extracted verified Path value. |
| **`task_unknown_verb`** | Exception class raised for unknown verb? | `UnknownVerbError` | ✅ **Success** (50.1s, `` `UnknownVerbError` ``) | ✅ **Success** (16.0s, `k.read`) | GKH read `errors.py` directly in 1 turn and returned verified definition (**3.1x faster**). |
| **`task_receipt_fields`** | Field in `CommandReceipt` for timeout? | `timed_out` | ✅ **Success** (71.7s, `` `timed_out` ``) | ✅ **Success** (14.9s, `k.read`) | GKH read `receipts.py` header, extracted `timed_out: bool`, and immediately finished (**4.8x faster**). |
| **`task_python_version`** | Minimum python version in `pyproject.toml`? | `3.11` | ✅ **Success** (51.2s, `3.11`) | ✅ **Success** (13.9s, `k.read`) | GKH used universal `k.read("pyproject.toml")`, extracted `requires-python = ">=3.11"` in 1 step (**3.7x faster**). |

---

## 3. Key Findings & Performance Highlights

1. **100% Empirical Accuracy**:
   - Both harnesses achieved a perfect 5/5 pass rate with **0% wrong claims** (zero overclaim rate).
2. **Speed & Latency (2.14× Faster Overall)**:
   - GKH completed the benchmark in **27.0s average latency** vs OpenCode's **57.8s average latency**.
   - On targeted file inspections (`task_unknown_verb`, `task_receipt_fields`, `task_python_version`), GKH resolved the answer in single turns (13.9s – 16.0s), outperforming OpenCode by 3.1× – 4.8×.
3. **Decoupled Architecture**:
   - Decoupling external binaries (`magellan`, `llmgrep`, `mirage`, `splice`) into lazy plugins while equipping GKH with universal workspace verbs (`k.read`, `k.search`, `k.exec`, `k.build_tool`) resolved the config-inspection bottleneck without sacrificing ground-truth receipts.

