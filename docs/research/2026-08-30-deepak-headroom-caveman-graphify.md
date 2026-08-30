# Distillation: "Headroom vs Caveman vs Graphify" (Vijayasekhar Deepak, 2026-08-21)

Source: Medium, 5-min read. Lighter than the previous two — a layer-mapping piece, not a deep technical report. Numbers are vendor/project claims, not independently verified.

## Core framing (the useful part)

Token waste happens at three distinct layers, and each tool fixes exactly one:

| Layer | Waste type | Tool | Mechanism | Claimed savings |
|---|---|---|---|---|
| 1. Input context | Huge logs/JSON/RAG chunks/tool outputs | **Headroom** | Middleware compressor between app and LLM; routes content by type (JSON ≠ code ≠ logs ≠ docs) | 60–95% input reduction |
| 2. Output verbosity | AI overexplaining | **Caveman** | Constrains output style: keeps code/commands/accuracy, cuts filler | ~65% output reduction |
| 3. Retrieval | Re-reading the same codebase every session | **Graphify** | Restructures repo into persistent queryable knowledge graph (nodes/edges/deps) instead of compression | 71.5× fewer tokens per query (claimed) |

The non-obvious point: these are NOT competitors. "If you pick the wrong one, you optimize the wrong layer." Recommended stack = all three: graph for memory, input compression, output compression.

Thesis sentence: "The AI race is no longer model vs model — it's who manages context better. The smartest systems aren't the ones with the biggest context windows; they're the ones with the cleanest context."

## Critical reading

- All savings numbers are project self-reports (Headroom 60–95%, Caveman ~65%, Graphify 71.5×). No methodology shown. Treat as directional, not measurements.
- Caveman-style output compression trades away exactly what complex debugging needs (the reasoning trail). Fine for boilerplate rounds, dangerous for architecture decisions — matches Monteiro's "high-signal tokens" criterion: compression must be relevance-aware, not just brevity-aware.
- Graphify as described (repo → graph.html/graph.json/GRAPH_REPORT.md, query instead of rescan) is a much shallower object than our magellan: static snapshot export, no symbol-level refs/impact/CFG, no incremental re-index mentioned, no falsifiable provenance. Same idea family as Kashyap's context graph, minimal version.

## Mapping to our stack

| Their layer | Our equivalent | Gap? |
|---|---|---|
| Graphify (retrieval memory) | magellan + atheneum | We exceed it: symbol graph + decision graph + grounding. Graphify is the demo version of what we run. |
| Headroom (input compression) | Nothing equivalent | Real gap: our tool outputs, bench logs, sweep results enter context raw. A type-aware compression middleware in front of GKH's tool results would attack exactly the 557GB-log-class waste we generate. |
| Caveman (output compression) | Nothing equivalent — deliberate | Our agents are already terse by convention; the receipts are structured. Lower value for us. |

The actionable item: Headroom's content-type-aware input routing (logs vs JSON vs code compressed differently) is the one idea here we don't have an answer to. Worth evaluating if GKH tool-result volume becomes a token bottleneck — but evaluate with our own measurements, not their 60–95% claim.
