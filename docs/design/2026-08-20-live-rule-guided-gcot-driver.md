# Specification: Live Rule-Guided GCOT Driver Steerage (`run_agent_loop`)

Date: 2026-08-20  
Status: Accepted / In Progress  
Target Components: `src/grounded_kernel/driver.py`, `src/grounded_kernel/rules.py`, `src/grounded_kernel/kernel.py`

---

## 1. Executive Summary

This document specifies the integration of Guided Chain-of-Thought (GCOT) and dynamic rule graph learning directly into the agent driver runtime (`run_agent_loop`).

Instead of executing blindly, the driver:
1. **Recalls Active Invariants**: Retrieves top-utility rule nodes matching the task from `data/rule_graph_seed.json` via `k.recall_rules`.
2. **Steers In-Flight Generation**: Employs `llm.guided_complete` / `k.guided_serve` to detect banned reasoning/code patterns before execution and steer the assistant back to compliance.
3. **Settles Rule Utility Dynamically**: Automatically rewards helpful rules on `PASS` audits and penalizes unhelpful/violating rules on `FAIL` audits via `k.rule_outcome` and `k.settle_interventions`.

---

## 2. Architecture & Execution Flow

```
Task Statement: "Investigate and fix conv1d cache alignment"
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 1. Rule Recall & Invariant Injection (k.recall_rules) │
└────────────────────────┬───────────────────────────────┘
                         │ Recalls Top-K matching rules by utility
                         ▼
┌────────────────────────────────────────────────────────┐
│ 2. Guided Completion & Interception Loop (GCOT)        │
│   • Model drafts reasoning + Python code block         │
│   • Banned pattern detector scans in-flight tokens     │
│   • If violation detected (e.g. skip-the-test):        │
│       Intercepts & appends steerage prompt             │
│   • Microcompacts older turns with ContextPager        │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 3. Sandboxed Execution & Dual Auditor Gate             │
│   • AST Sandbox executes valid code block              │
│   • Final check runs k.audit_deliverables & cargo test │
└────────────────────────┬───────────────────────────────┘
                         │
         ┌───────────────┴───────────────┐
         ▼                               ▼
    [PASS Verdict]                [FAIL Verdict]
k.rule_outcome(id, helped=True)  k.rule_outcome(id, helped=False)
k.settle_interventions(PASS)     k.settle_interventions(FAIL)
```

---

## 3. Subsystem Specifications

### A. Driver Parameter & Setup (`run_agent_loop`)
- Signature extension:
  ```python
  def run_agent_loop(
      k,
      task_statement: str,
      max_turns: int = 10,
      max_tokens: int | None = None,
      session_id: str = "default_session",
      reviewer=None,
      feedback_budget: int = 2000,
      audit_on_done: bool = True,
      guided: bool = True,
  ) -> dict:
  ```
- When `guided=True`:
  - Calls `k.recall_rules(task_statement, top_k=3)`.
  - Injects formatted rule constraints into `ContextGraph.root_invariants` and the system prompt.

### B. In-Flight Turn Generation
- When `guided=True`:
  - Turn completion routes through `llm.guided_complete` with `kernel=k`, `session_id=session_id`, `task_id=task_statement`.
  - Any generated segment matching banned patterns (such as `skip-the-test`, `defer-work`, `fake-result`, `shortcut`) is caught in-flight, logged to the ledger, and intercepted with corrective guidance.

### C. Post-Loop Outcome Settlement
- When the task completes:
  - If `verdict == "PASS"`:
    - Calls `k.settle_interventions(session_id, verdict="PASS")`.
    - Calls `k.rule_outcome(rule_id, helped=True)` for all recalled rules.
  - If `verdict == "FAIL"`:
    - Calls `k.settle_interventions(session_id, verdict="FAIL")`.
    - Calls `k.rule_outcome(rule_id, helped=False)` for rules involved in failed execution.
- Ensures atomic updates to `data/rule_graph_seed.json`.

---

## 4. Invariants & Guarantees

1. **Zero Hallucination of Verification**: Rule utility is updated strictly based on verified `k.audit_deliverables` and compiler receipts, never synthetic scores.
2. **Graceful Fallback**: If `data/rule_graph_seed.json` is missing or empty, `recall_rules` returns an empty rule list and the driver continues unhindered.
3. **Lossless Accounting**: Intervention traces and utility adjustments are recorded into the session verdict ledger without disrupting task execution.
