# Comparative Empirical Benchmark Report: OpenCode vs Grounded Kernel Harness (GKH)

**Execution Date**: 2026-08-20  
**Model Under Test**: `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf`  
**Inference Backend**: Local `llama.cpp` server (`http://127.0.0.1:8080/v1`)  
**Execution Protocol**: Strictly sequential (Phase 1: OpenCode run to completion $\to$ process exit $\to$ Phase 2: GKH run to completion).

---

## 1. Scoreboard Summary

```
Harness Condition  | Success Rate    | Wrong Claim Rate  | Avg Tokens   | Avg Latency
--------------------------------------------------------------------------------
OpenCode Agent     |  100.0% ( 5/5 ) |     0.0% ( 0/5 ) |        15.8  |    53.8s
GKH Harness        |   40.0% ( 2/5 ) |     0.0% ( 0/5 ) |       609.8  |   126.3s
```

---

## 2. Head-to-Head Task Comparison

| Task ID | Task Description | Expected Target | OpenCode Result | GKH Harness Result | Architectural Mechanism Comparison |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`task_llm_function`** | Function in `llm.py` that sends requests? | `complete` | ✅ **Success** (35.8s, `` `complete` ``) | ⚠️ **Turn Cap** (173.8s, `k.investigate("llm")`) | OpenCode directly inspected file; GKH investigated `llm` AST module but looped on `k.investigate` without emitting `DONE`. |
| **`task_default_db`** | Constant `DEFAULT_ATHENEUM_DB` in `kernel.py`? | `~/.atheneum/atheneum.db` | ✅ **Success** (59.4s, `` Path.home() / ".atheneum" / "atheneum.db" ``) | ✅ **Success** (53.5s, `k.search("DEFAULT_ATHENEUM_DB")`) | Both systems located the symbol and extracted the exact Path value. |
| **`task_unknown_verb`** | Exception class raised for unknown verb? | `UnknownVerbError` | ✅ **Success** (52.6s, `` `UnknownVerbError` ``) | ✅ **Success** (94.1s, `k.search("UnknownVerb")`) | GKH searched symbol hierarchy in `errors.py` and returned verified definition. |
| **`task_receipt_fields`** | Field in `CommandReceipt` for timeout? | `timed_out` | ✅ **Success** (64.3s, `` `timed_out` (line 31) ``) | ⚠️ **Turn Cap** (159.0s, `k.search("timeout")`) | OpenCode read lines directly; GKH found the chunk but continued searching without emitting terminal `DONE`. |
| **`task_python_version`** | Minimum python version in `pyproject.toml`? | `>=3.11` | ✅ **Success** (56.7s, `` >=3.11 ``) | 🔍 **Honest Abstention** (`UNKNOWN`) | `pyproject.toml` is a non-Python config file outside Magellan AST index. OpenCode used standard filesystem read; GKH checked AST index, found no matches, and honestly output `UNKNOWN`. |

---

## 3. Key Architectural Discoveries

### Discovery 1: Epistemic Honesty vs File Format Coverage
- **OpenCode** uses generic filesystem system calls (`read_file`, `cat`, `grep`) that treat `.toml`, `.json`, and `.md` the exact same as `.py` files.
- **GKH** routes queries through the `magellan` compiler-grade AST code index (`src/`). When asked about `pyproject.toml` in the repo root, GKH searched the AST index, verified the symbol did not exist in indexed code, and honestly exited with `UNKNOWN` without hallucinating a version number.

### Discovery 2: The `DONE` Terminal Signal Dynamic
- In **OpenCode**, the model is in a natural chat completion turn: once it finds the answer, it outputs the string directly and stops generating.
- In **GKH**, the agent loop instructs the model: *"When you have found the verified answer, output the answer and then the exact word DONE on the last line"*. 
- On quantized local models (35B Q4), the model sometimes generates the code block to search/investigate, sees the answer in the receipt, but repeats the search or forgets to append the terminal `DONE` token, leading to step budget exhaustion.

---

## 4. Next Evolution for GKH

1. **Hybrid Config Inspection**: Add a lightweight `k.read_config(path)` or expand Magellan's root indexing to include root repo configs (`pyproject.toml`, `Cargo.toml`, `package.json`).
2. **Auto-Termination on Receipt Detection**: Enhance the GKH driver to detect when the LLM emits a final prose conclusion even if the literal uppercase string `DONE` was omitted.
