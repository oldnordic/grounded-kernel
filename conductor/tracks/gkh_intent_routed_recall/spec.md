# Track Specification: GKH Intent-Routed Recall — Typed Surfaces + Graph-Walk Navigation

## 1. Overview
`k.recall` (kernel.py:1294) is a single undifferentiated lexical query: cold-store nodes + `atheneum search` + `atheneum thread`, returning shallow id/kind/name/score stubs. The model cannot express *what kind* of thing it is looking for (pending task? discovery? wiki article? recent event? exact fact?), cannot graph-walk from an entry node to what it needs (`atheneum navigate` is unexposed), and gets no entity bodies. Per the usability-telemetry principle (memory 942773): surfaces the model can't navigate add no value; routing is the fix, per-route telemetry is the feedback loop for future iteration.

Depends on: `gkh_campaign_observability` (FR2 origin/status split) — this track adds per-route counters on top.

---

## 2. Functional Requirements

### FR1: Intent-Routed Recall Verb (`kernel.py`)
Extend recall with explicit routes, each mapping to one atheneum surface:
- `k.recall_tasks(status=None, project=None)` → kanban (`atheneum task-list`) — "what's pending / what should I work on"
- `k.recall(topic, ...)` → discoveries/decisions (existing search + thread, unchanged default) — ALSO the fuzzy lookup route: banked details by words/topics WITHOUT needing the entity id (lexical search + bodies, below)
- `k.recall_wiki(topic, ...)` → `atheneum wiki-search` — "an article related to this or that"
- `k.recall_recent(kind="discoveries"|"sessions"|"events", since=None, limit=N)` → `discoveries-recent` / `sessions-recent` / `events-recent` — "what happened lately". `since` accepts human windows ("5m", "3h", "2d") parsed to a cutoff timestamp; results carry created_at so filtering is client-side and exact.
- `k.recall_fact(key)` → `atheneum query_memory` exact-key lookup — known-item retrieval
- Every route returns entity BODIES (bounded by budget), not stubs: id, kind, name, created_at, plus the content/observation text truncated to budget. Honest-abstain payloads when a surface is unavailable.

### FR2: Graph-Walk Verb — associative "mind-map" recall (`kernel.py`)
- `k.navigate(query, depth=2, k=8, budget=600)` → `atheneum navigate` — entry-point search by words/topics + BFS subgraph with typed edges (caused_by/led_to/related). This is the associative route: "related to this topic — what comes from it?" The model enters at fuzzy entry points and walks outward along edges, reading neighborhoods like a mind map.
- Output shape: entry points, then per-node {id, kind, name, created_at, edges: [{type, direction, target_id, target_name}]} within budget, so a second hop is always possible by naming the next node. No wikilink flooding (edge filtering).
- Interpolation rule: entry-point search is fuzzy (lexical + graph neighborhoods), so near-misses surface their subgraphs — but when truly nothing matches, return an honest `available: false` payload listing the routes that might have it (wiki? recent? tasks?), never a fabricated neighborhood.

### FR3: Per-Route Usage Telemetry (`kernel.py`, `efficiency.py`)
- `RecallEvent` gains `route` field (tasks/wiki/recent/fact/navigate/search+thread).
- Efficiency receipt gains per-route counters: calls, returned_nothing rate, tokens injected per route — the data that drives future verb redesign (per usability-telemetry principle).

### FR4: Verb Catalog Update (`kernel.py` VERBS + docstrings)
- One-line-per-verb catalog entries so the model can self-route: each entry names the intent it serves ("looking for pending work →", "looking for how X connects →").

---

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs/placeholders; every route executes the real atheneum CLI surface or returns an honest unavailability payload.
- **Fail-First TDD:** `tests/test_intent_routed_recall.py` first: each route calls the correct atheneum subcommand (mocked transport), bodies are returned within budget, navigate returns typed edges, per-route counters land in the receipt, catalog entries exist for all routes.
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite green.
- **Out of scope:** changing atheneum itself, ranking/scoring changes, embedding search, magellan/llmgrep/mirage/splice verb redesign (separate track when telemetry shows friction there).
