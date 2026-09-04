# Grounded Kernel Harness (GKH) API Reference

**Authoritative Verb & Data Contract Specification**
*Last updated: 2026-08-20*

---

## 1. Connection & Initialization

### Local Kernel Connection
```python
from grounded_kernel import connect

k = connect(
    project_or_db="magellan",       # Project name or explicit Path to .db
    cwd="/home/feanor/Projects/magellan",  # Optional working directory
    atheneum_db=None,               # Optional explicit atheneum DB path
    timeout=60,                     # Command timeout in seconds
    gate_timeout=900,               # Full test gate timeout
)
```

### Remote Distributed Kernel Connection
```python
from grounded_kernel import connect

# Connect transparently to a remote GKH worker node (e.g. Strix)
k_remote = connect(
    remote="http://192.168.1.206:9090",
    auth_token="<secret_bearer_token>",
    timeout=120,
)
```

---

## 2. Core Verbs & Categories

### A. Context & Memory Management
- **`k.open_thread(thread_id: str, title: str, invariants: list[str] | None = None, budget: int = 400) -> Response`**
  Opens a named investigation/action thread in the topological context graph.
- **`k.close_thread(thread_id: str, summary: str, archive_db_path: str | None = None, budget: int = 400) -> Response`**
  Closes and durably archives a thread to SQLite, collapsing it in active context to a 1-line summary edge.
- **`k.recall_thread(thread_id: str, archive_db_path: str | None = None, budget: int = 400) -> Response`**
  Recalls an archived thread and restores its nodes from SQLite disk store without vector search.
- **`k.compile_context(max_tokens: int = 4096, budget: int = 400) -> Response`**
  Compiles the 4-tiered token-budgeted prompt (Tier 0 Invariants, Tier 1 Active Mind-Map, Tier 2 Paged Working Set, Tier 3 Output Headroom).

### B. Code Navigation & Discovery
- **`k.investigate(symbol: str, budget: int = 400, path: str | None = None) -> Response`**
  Returns definition + callers + callees in ONE structured packet.
- **`k.context(symbol: str, budget: int = 1500, path: str | None = None, depth: int = 2) -> Response`**
  Priority-ranked context pack, magellan-backed via `investigate()`. Thin alias, not a
  separate index build — an earlier version built a fresh per-workspace SQLite index
  (`grounded_index`) first and fell back to `investigate()` on exception, but that index
  build could hang indefinitely on slow/COW filesystems with no exception raised, so the
  fallback never triggered. Now always routes through the same magellan path as
  `investigate()`.
- **`k.search(pattern: str, budget: int = 400) -> Response`**
  Grep-style regex/string search over the repository; zero matches returns `found: False`.
- **`k.impact(symbol: str, depth: int = 3, budget: int = 400) -> Response`**
  Computes blast radius: forward impact and affected records up to specified depth.
- **`k.navigate(question: str, budget: int = 400) -> Response`**
  Natural language graph traversal over the codebase index.
- **`k.recall(topic: str, budget: int = 300, project: str | None = None) -> Response`**
  Searches Atheneum memory and walks decision threads with provenance. Atheneum's search
  is a hash-projected bag-of-tokens/graph-BFS index, not a neural embedding model. Pass
  `project` to scope both the search and thread-walk to one project.

### C. Review & Execution
- **`k.edit(path: str, search: str, replace: str) -> Response`**
  Applies a surgical string substitution to `path` with whitespace tolerance and sliding-window fuzzy match suggestions if exact target is missed.
- **`k.patch(patch_str: str, strip: int = 1) -> Response`**
  Applies unified diff patch to the repository.
- **`k.review_changes(repo: str | None = None, depth: int = 2) -> Response`**
  `git diff` $\to$ changed symbols $\to$ blast radius $\to$ minimal read set.
- **`k.verify(scope: str = "narrow", repo: str | None = None) -> Response`**
  Executes the repository gate (`cargo check -j 4`, `cargo test -j 4 -- --test-threads=1` or `pytest`) with raw receipts and resource budgeting.
- **`k.rerun(receipt: CommandReceipt | dict, budget: int = 400) -> Response`**
  Re-executes a recorded command and diffs the output (subagent verification protocol).

### D. Deliverable & Security Audits
- **`k.audit_deliverables(path: str, claims: list[dict] | None = None, budget: int = 1200) -> Response`**
  Deterministic floor: AST/regex banned-pattern scan + test re-execution + claim re-execution.
- **`k.audit_security(path: str, budget: int = 1200) -> Response`**
  Scans git diff for secret leaks (masked), dangerous system calls, and dependency manifest deltas.
- **`k.audit_pair(path: str, task_statement: str, claims: list[dict] | None = None, budget: int = 1200) -> Response`**
  Adversarial LLM auditor pair evaluating solution against task requirements.

### E. LLM Inference & Steering
- **`k.serve(prompt: str, system: str | None = None, max_tokens: int = 1024, budget: int = 400) -> Response`**
  Queries the configured LLM endpoint (`GKH_LLM_BASE_URL`, `GKH_LLM_MODEL`).
- **`k.guided_serve(prompt: str, system: str | None = None, max_segments: int = 8, budget: int = 400) -> Response`**
  Queries LLM with real-time Guided Chain-of-Thought (GCOT) rule interception.
- **`k.recall_rules(task_statement: str, top_k: int = 5, budget: int = 400) -> Response`**
  Retrieves relevant rule-graph nodes matching task statement ordered by utility.
- **`k.rule_outcome(rule_id: str, helped: bool, budget: int = 400) -> Response`**
  Updates rule utility based on task outcome and persists to disk.

### F. Subagents, Skills & Plugins
- **`k.spawn(task: str, budget: int = 2000, max_turns: int = 10, timeout_s: int = 300) -> Response`**
  Forks an isolated subagent session; accepted only after parent `k.rerun` verifies all claimed receipts.
- **`k.learn_skill(name: str, recipe: list[dict], receipts: list[dict], budget: int = 400) -> Response`**
  Captures a verified command sequence as a reusable skill. Each recipe step is a dict with a `"verb"` key (kernel verb or `plugin.verb`) plus that verb's arguments.
- **`k.run_skill(name: str, budget: int = 400) -> Response`**
  Executes a verified skill step-by-step through the kernel.
- **`k.list_plugins(budget: int = 400) -> Response`**
  Lists all registered plugins with their manifest purpose or quarantine status.
- **`k.register_plugin(name: str, module: str, purpose: str, budget: int = 400) -> Response`**
  Dynamically registers a new Python plugin module into the harness.
- **`k.evolve_skill(name: str, eval_tasks: list[dict] | None = None, budget: int = 400) -> Response`**
  Reflectively mutates and evolves a skill recipe using trajectory trace mining and state invariant verification.
- **`k.evolve_plugin(name: str, code: str | None = None, eval_tasks: list[dict] | None = None, budget: int = 400) -> Response`**
  Reflectively mutates and evolves a Python plugin module against zero-tolerance anti-cheat gates.
- **`k.dream(min_utility: float = 0.20, dry_run: bool = False, budget: int = 400) -> Response`**
  Consolidates closed SQLite threads, prunes rotted rules, and distills new verified invariants.
- **`k.plugin(name: str, **config) -> PluginHandle`**
  Returns the lazy plugin handle to invoke plugin verbs (e.g. `k.plugin("atheneum").thread(...)`).


---

## 3. Response Envelope Data Contract

Every verb returns a `Response` object containing:

```python
class Response:
    verb: str                    # Name of the verb (e.g. "open_thread", "investigate")
    payload: dict                # Typed result data
    provenance: Provenance       # List of CommandReceipt objects, timestamps, DB paths, git HEAD
    truncated: bool              # True if payload was truncated to fit budget
    token_estimate: int          # len(json) // 4 heuristic estimate
```

---

## 4. Driver & Context Pager API

```python
from grounded_kernel.driver import run_agent_loop, ContextPager
from grounded_kernel.llm import complete

# ContextPager microcompacts conversation history while preserving critical context:
# - k.read content preserved up to 2048 chars (commit b8604d1ae7, driver.py:166-218)
# - Exec stdout/stderr snippet preserved up to 500 chars (250+250 middle truncation) (commit a85f36cde4, driver.py:194-209)
# - Compaction budget ceiling: max(8192, max_prompt_tokens * 4) chars before eliding older content
pager = ContextPager(k, max_prompt_tokens=4096)
paged_messages = pager.page_messages(messages, current_turn=3)

# Agent loop executing Python code blocks against kernel k with GCOT rule steerage
# Temperature resolution order: explicit temperature argument -> GKH_DRIVER_TEMPERATURE -> GKH_LLM_TEMPERATURE -> 0.0 (driver.py:1166-1182)
result = run_agent_loop(
    k,
    task_statement="Find the definition of complete in src/grounded_kernel/llm.py",
    max_turns=10,
    max_tokens=2048,
    session_id="eval_session",
    audit_on_done=True,
    guided=True,
    temperature=0.0,
)
# run_agent_loop returns a result dict (not a tuple): keys include
# status, messages, receipts, usage, compaction_events, gcot_interventions,
# tool_mode, terminal_diagnostic, max_tokens, task_ledger (status card or None),
# control_token_strikes.
# status: "DONE" | "UNKNOWN" | "max_turns_exhausted" | "DOSE_EXCEEDED" | "INFRA_ERROR" | "stalled_repetition" | "TRUNCATION_LOOP"

# LLM complete() uses Server-Sent Events (SSE) streaming by default (stream: true, stream_options: {"include_usage": true})
# Disconnects survive with partial tokens and usage["stream_interrupted"] = True (llm.py:72-168)
# Non-streaming fallback: set GKH_LLM_STREAM=0
# Per-phase routing: callers can pass phase="MUTATOR" / phase="REVIEWER", or explicit base_url/api_key/model overrides.
# Env vars resolve per phase before falling back to global:
# - GKH_LLM_MUTATOR_BASE_URL, GKH_LLM_MUTATOR_API_KEY, GKH_LLM_MUTATOR_MODEL (volume generation / local endpoint)
# - GKH_LLM_REVIEWER_BASE_URL, GKH_LLM_REVIEWER_API_KEY, GKH_LLM_REVIEWER_MODEL (adversarial gate / frontier API)
# Fallback: GKH_LLM_BASE_URL, GKH_LLM_API_KEY, GKH_LLM_MODEL
content, err, usage = complete(paged_messages, max_tokens=2048, phase="MUTATOR")
```

## 4b. Typed Endpoint Connector & iGPU/NPU Router (`endpoint.py`)

```python
from grounded_kernel import Endpoint, Router, RouteError
from grounded_kernel.endpoint import health, props, context_window, chat, speed_probe

# Typed endpoints: route is "igpu" | "npu". No hardcoded ports - NPU endpoints
# come from STRIX_NPU_BASE_URL or explicit construction (FastFlowLM picks ports dynamically).
ep = Endpoint(base_url="http://strix:8080/v1", name="strix-igpu", route="igpu")

# health(): tries {root}/health, then {base_url}/health, then {base_url}/models
# as liveness fallback (FastFlowLM serves no /health; live-verified 2026-09-02);
# never raises on connection failure -> HealthReport(available=False, reason=...).
# props()/context_window(): /v1|/v1beta suffix stripped to root /props first
# (llama.cpp serves /props at root), suffixed path as fallback - shared with
# llm.py:probe_server_context_window via llm.probe_server_props.
h = health(ep)
n_ctx = context_window(ep)

# chat(): OpenAI chat/completions; captures content, reasoning_content, usage
# (incl. prompt_tokens_details.cached_tokens), finish_reason, measured decode tok/s.
# reasoning_effort and chat_template_kwargs pass through verbatim.
r = chat(ep, [{"role": "user", "content": "ping"}], max_tokens=32,
         reasoning_effort="off", chat_template_kwargs={"enable_thinking": False})

# speed_probe(): health AND serving health - a tiny timed generation measuring
# real tok/s (a 200 /health says nothing about decode slowdowns under spill).
probe = speed_probe(ep, max_tokens=32)

# Router: explicit preference wins; "auto" picks the healthy endpoint with the
# largest probed context window, NPU preferred on ties (power efficiency).
# Nothing qualifies -> RouteError with per-endpoint skip reasons.
router = Router.from_env()  # GKH_LLM_BASE_URL -> igpu, STRIX_NPU_BASE_URL -> npu
ep = router.pick(preference="auto", min_context=32768)
```



---

### G. Live Plugin Synthesis & Persistence
- `k.register_plugin(name, module, purpose, budget=400) -> Response`: Register an installed module path.
- `k.register_plugin_code(name, code, purpose=None, budget=400) -> Response`: Validate AST syntax, persist to `~/.grounded_kernel/plugins/{name}.py` and Atheneum memory (`gkh_plugin_{name}`), and register live on `k.plugins.{name}`.
- `k.compose_plugin(name, workflow_spec, code=None, eval_tasks=None, budget=400) -> Response`: Synthesize, evaluate against `EvolutionGate`, persist, and mount a multi-tool composite plugin on `k.plugins.{name}`.
- `k.load_persisted_plugins(budget=400) -> Response`: Scan disk and Atheneum memory to discover and register all saved plugins.
- `k.list_plugins(budget=400) -> Response`: List registered plugins with manifest or quarantine status.


---

## 5. A/B Evaluation & Evolution Benchmark API (`ab_eval.py`)

Run automated comparative evaluation testing raw LLM vs Grounded Kernel Harness, and reflectively evolve capabilities from failure traces:

```bash
# 1. Run benchmark against local llama.cpp endpoint
python -m grounded_kernel.ab_eval run \
    --limit 5 \
    --output eval_results.jsonl \
    --seed 42 \
    --max-tokens 2048

# 2. Generate comparative summary report table
python -m grounded_kernel.ab_eval report --input eval_results.jsonl

# 3. Mine failure traces and reflectively evolve skills/plugins
python -m grounded_kernel.ab_eval evolve --input eval_results.jsonl --limit 3
```

