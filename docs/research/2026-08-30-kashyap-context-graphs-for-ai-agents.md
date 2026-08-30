# Distillation: "Context Graphs for AI Agents" (Vaibhav Kashyap, 2026-08-14)

Source: Medium, 22-min read. Marked IMPORTANT by Luiz. Core claim: next-gen agents need more than vector search + bigger windows — they need Entities + Relationships + State + History + Decisions.

## Core idea

A Context Graph stores not just what exists but how things connect, what happened before, and WHY decisions were made. The canonical failure: agent generates compiling code that fails review because unwritten rules (tenant validation, orchestrator-only writes, deprecated exception classes, incident-derived rules) were scattered across Jira/PRs/ADRs/people's heads.

Key distinction from Knowledge Graph: a KG stores facts; a Context Graph asks "what does this relationship mean for THIS task, at this moment, under these rules, based on previous decisions?"

## The six components

1. **Entities** — nodes: Class, Endpoint, Table, Rule, ADR, PR, Incident, Test, Skill
2. **Relationships** — CALLS, EXPOSES, WRITES_TO, REQUIRES_PERMISSION, FOLLOWS_PATTERN, GOVERNED_BY, CREATED_AFTER (incident)
3. **Properties + confidence + provenance** — every edge carries source (static-analysis=1.0 vs llm-inference=0.62); agent can answer "why do you believe this?"
4. **Time validity** — `validUntil`/`validFrom` on pattern edges; without it agents learn outdated conventions
5. **Decision traces / reasoning memory** — `Approach-A REJECTED_BECAUSE ArchitectureRule-42`; rejected approaches stored so the next agent doesn't repeat them. PR review comments harvested as learned rules (`Rule LEARNED_FROM PR-11882`)
6. **Short-term (thread) vs long-term (cross-session) memory** split

## The retrieval argument (the quotable part)

Vector search asks "what text looks similar?"; context graph asks "what is CONNECTED to this task?" The ADR that governs an endpoint may be semantically dissimilar to the request yet architecturally decisive. Correct architecture is hybrid: vector (discovery) + graph traversal (connected importance) + keyword (exact names) + metadata filters.

Context budget framing: graph as context ROUTER — "smallest connected set needed for this decision," not "how much can I push in."

## The skill/graph separation (most useful pattern)

- Skills tell the agent HOW (procedure, portable across repos)
- Context Graph tells WHAT IS TRUE HERE (repo-specific facts)
- Result: SKILL.md shrinks to a procedure that calls `get_task_context(...)`; repo specificity lives in the graph, not the skill. Graph doubles as a VALIDATION layer post-generation (does output follow architecture? security? tenancy? tests?)

## Build/deployment guidance

- Start: ONE repo, ONE skill, ~10 node types, ~10 edge types. JSON/NetworkX/SQLite is fine for v1; Neo4j when it earns it
- Indexer sources: static code analysis, repo interfaces/DDL, git history (commits/PRs carry the "why"), ADRs/markdown, SKILL.md files
- Incremental updates via git diff → re-index changed files + affected edges only
- Bootstrap agent: repo archaeology on first entry (2-3 representative endpoints → populates graph)
- Human-correctable: `status = deprecated/active`; wrong context is a new hallucination source
- Multi-agent: graph as shared organizational memory — one agent's discovery is immediately visible to others (vs duplicate/conflicting per-agent search)

## Honest framing

- Term is still evolving, no fixed standard
- Author's projection: mature AI-native repos = three layers: CODE (what) + SKILLS (how) + CONTEXT GRAPH (what's true here / why)

## Mapping to OUR stack — this is the important part

We already operate almost exactly this architecture, independently built:

| Article concept | Our equivalent |
|---|---|
| Context Graph (entities+edges+provenance) | atheneum knowledge graph (concepts, discoveries, decisions, edges) |
| Static-analysis edges (CALLS, EXPOSES, WRITES_TO) | magellan symbol graph (find/refs/context/impact) |
| Decision traces (REJECTED_BECAUSE) | atheneum discoveries + decision threading (`atheneum thread`) — e.g. rejection 1013113 of agy's hardcoded D2-D4 |
| Confidence + provenance per edge | grounded claims (pin_grounded_claim: file+AST hash+symbol) — falsifiability the article only wishes for |
| Time validity (validUntil) | partial: memory superseding in atheneum maintain; NOT systematic |
| Skills=HOW / graph=WHAT | our SKILL.md files + magellan/atheneum split — matches |
| Hybrid retrieval (vector+graph+keyword) | we deliberately run NO vectors: graph traversal + lexical + symbol lookup (AGENTS.md policy). Article assumes vector; we bet against it |
| Shared multi-agent memory | envoy + message bus + atheneum shared DB |
| PR-review rule harvesting (LEARNED_FROM) | NOT implemented — our review learnings go to discoveries manually |
| Graph as post-generation VALIDATION layer | partial: banned-pattern lint + gates, but not graph-constraint validation of generated code |
| Incremental re-index via git diff | magellan watch/refresh — implemented |
| Bootstrap archaeology agent | partially: magellan-diff + session-digest; no structured "populate graph from repo" pass |

Gaps worth stealing:
1. **Systematic time-validity on edges** (pattern deprecated_from/valid_until) — we discover staleness ad hoc
2. **PR/review-comment → rule harvesting as an automated pipeline** (we do it by hand via store_discovery)
3. **Graph-as-validator**: post-codegen check that output satisfies graph constraints (we gate on tests/lint, not on architecture rules)
4. **Confidence-tiered edges** (FACT/OBSERVATION/INFERENCE/DECISION/RULE taxonomy) — atheneum has confidence scores but not this explicit taxonomy

Article validates the independent-invention thesis: our magellan+atheneum+envoy stack IS a context graph implementation, built from the code side rather than the enterprise-knowledge side. The article's version has no code-index depth; ours has no enterprise-decision ingestion depth. The union is the full picture.
