# Track Specification: GKH DSH Architectural Steals

## 1. Overview
This track adapts three high-leverage architectural patterns identified during the DeepSeek Harness (`dsh`) codebase analysis into Grounded Kernel Harness (`grounded-kernel`):
1. **Reversible Plugin Lifecycle (Cordis Unwind Semantics):** Enable dynamic unregistration and rollback checkpoints for in-memory Python plugins synthesized during evolutionary episodes.
2. **Typed Lifecycle Event Seams:** Decouple inline driver checks into a typed event bus (`agent/pre_step`, `tools/pre_execute`, `tools/post_execute`, `gate/post_verify`).
3. **Composed-Tree Introspection (`gkh inspect`):** Add CLI and kernel introspection displaying the active tree (models, tools, mounted plugins, gate oracles, task context).

---

## 2. Functional Requirements

### FR1: Reversible Plugin Lifecycle (`src/grounded_kernel/plugins/__init__.py`)
- `PluginManager.unregister_plugin(name: str) -> bool`: Safely deregister a plugin, removing its verbs from the active namespace and clearing its module reference.
- `PluginManager.checkpoint() -> int`: Return a snapshot ID of currently registered dynamic plugins.
- `PluginManager.rollback_to_checkpoint(checkpoint_id: int) -> list[str]:` Unwind all plugins registered after the checkpoint was created, matching Git rollback transactions.

### FR2: Typed Event Bus (`src/grounded_kernel/events.py` & `src/grounded_kernel/driver.py`)
- Define typed events:
  - `PreStepEvent(turn: int, max_turns: int, state: dict)`
  - `PreExecuteEvent(tool_name: str, args: dict, target_file: str | None)`
  - `PostExecuteEvent(tool_name: str, response: Response)`
  - `PostVerifyEvent(task_id: str, passed: bool, test_output: str, fitness_score: float)`
- Event listeners can inspect or intercept execution cleanly without polluting the core loop.

### FR3: Composed-Tree Introspection (`src/grounded_kernel/cli.py` & `src/grounded_kernel/kernel.py`)
- `k.inspect_tree(budget: int = 800) -> Response`: Returns a structured dictionary of the active composition.
- `gkh inspect` CLI verb: Renders a visual ASCII/Unicode hierarchy tree showing:
  - Active LLM backend URL & Model name
  - Git Head commit & workspace root
  - Mounted plugin names & purposes
  - Core verbs & registered dynamic tools
  - Active gate script / verification mode

---

## 3. Non-Functional & Quality Invariants
- **Zero Tolerance:** No `todo!`, no placeholders, no suppressed warnings.
- **Fail-First TDD:** Write `tests/test_dsh_steals.py` first, observe failing tests, implement fix, observe passing.
- **Backward Compatibility:** All existing 291 unit tests must continue to pass without modification.
