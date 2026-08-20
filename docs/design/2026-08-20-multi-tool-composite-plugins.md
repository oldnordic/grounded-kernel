# Specification: Multi-Tool Composite Plugin Synthesis

Date: 2026-08-20  
Status: Accepted / In Progress  
Target Components: `src/grounded_kernel/evolution/mutator.py`, `src/grounded_kernel/kernel.py`, `src/grounded_kernel/plugins/__init__.py`

---

## 1. Motivation & Background

In typical multi-turn agent workflows, models repeat deterministic sequences of exploratory and verification tool calls across turns:
1. `k.investigate(symbol)` (inspect definition and call sites)
2. `k.impact(symbol)` (measure blast radius / downstream dependents)
3. `k.verify(scope="narrow")` (run targeted regression suite)

Each turn introduces:
- ~500–1,500 tokens of redundant prompt context and message exchange.
- 1–4 seconds of LLM inference latency.
- Opportunities for syntax drift or hallucinated parameters.

By synthesizing **Composite Plugins**, sequential kernel verbs are bound into a single programmatic Python execution graph that passes intermediate data directly in-memory and returns a unified composite receipt.

---

## 2. Architecture & Flow

```
Agent / User Request: "Create a composite tool to trace blast radius and verify"
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 1. Composite Synthesis (ReflectiveMutator / Code)      │
│   • Generates AST-compliant Python plugin module       │
│   • Implements manifest() contract & VERBS dict        │
│   • Chains kernel verbs (investigate → impact → verify)│
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ 2. EvolutionGate & AST Security Validation             │
│   • Scans for banned dunders, os/subprocess exploits   │
│   • Evaluates against mock / test harness              │
│   • Rejects stubs, placeholders, or fake returns       │
└────────────────────────┬───────────────────────────────┘
                         │
         ┌───────────────┴───────────────┐
         ▼                               ▼
    [ACCEPTED]                       [REJECTED]
Persist to ~/.grounded_kernel/plugins/  Quarantine & log error
Write to Atheneum (gkh_plugin_<name>)
Mount on k.plugins.<name>
```

---

## 3. Subsystem Specifications

### A. Composite Plugin Contract
Every composite plugin is a self-contained Python module with:
1. `manifest() -> dict`:
   ```python
   {
       "name": "diagnostics",
       "purpose": "Trace symbol blast radius and run narrow verification",
       "commands": ["trace_and_verify"]
   }
   ```
2. `VERBS: dict[str, str]`: Mapping function names to signatures/descriptions.
3. Exported functions accepting `(kernel, *args, **kwargs) -> Response`:
   - Executing kernel verbs internally (`kernel.investigate`, `kernel.impact`, etc.).
   - Combining results into a single structured dictionary payload.

### B. Kernel Verb: `k.compose_plugin`
- Signature:
  ```python
  def compose_plugin(
      self,
      name: str,
      workflow_spec: str,
      code: str | None = None,
      budget: int = 400,
  ) -> Response:
  ```
- Operations:
  1. If `code` is provided: parses AST, verifies manifest and export functions.
  2. If `code` is `None`: invokes `ReflectiveMutator.synthesize_composite_plugin(name, workflow_spec)` to generate code.
  3. Validates via `EvolutionGate.evaluate_plugin`.
  4. On acceptance, invokes `k.register_plugin_code(name, code, purpose=workflow_spec)`.
  5. Persists to disk (`~/.grounded_kernel/plugins/{name}.py`) and Atheneum memory (`gkh_plugin_{name}`).
  6. Mounts handle live on `k.plugins.<name>`.

---

## 4. Verification & Invariants

1. **Zero Fake Work**: Composite plugins must execute real kernel primitives and return real provenance command receipts.
2. **Deterministic Isolation**: Plugins execute in sandboxed namespaces without filesystem/OS access outside Kernel API.
3. **Session Interoperability**: Synthesized plugins are discoverable and loadable across sessions via `k.load_persisted_plugins()`.
