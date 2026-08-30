# Distillation: Programmatic Tool Calling vs JSON — PwC Paper + Industry Timeline

Source: raw transcript already on file, misfiled as `2026-08-19-agent-memory-architecture-EjDN2EX2lOE.md`
(content has nothing to do with memory architecture — it's about tool-calling format, not context
storage; filename kept as-is to avoid breaking any existing links, this distillation is the real index).

## The paper

"The Bitter Lesson of Tool Calling" — Eshan Patel, Sahil Sen, Elias Lumer, Vamsi Kumar Sabbella,
PwC's commercial technology/innovation office (not a frontier lab — a consultancy with no stake in
flattering any one vendor's models). Berkeley Function-Calling Leaderboard v4: 309 tasks, 8
categories, 14 models spanning Nov 2024 - Jul 2026, temperature zero, deterministic scoring.

**Mechanism compared:** JSON tool calling = model emits a structured call object per turn, driver
executes it, result re-enters context, repeat. Programmatic tool calling (code mode) = tools compiled
to typed function stubs, model writes ONE script importing/calling them, driver runs it once in a
subprocess, captures output, done — no round-trip per call.

## Headline results (paper's own aggregate claims, the reliable part)

- Programmatic tool calling matches or beats JSON in 11/14 models on the main benchmark.
- Parallel fan-out (7-48 simultaneous calls): 13/14 match or beat baseline. GPT-5 jumps 71.9% ->
  96.9%. JSON has a real ceiling here — Claude Sonnet 5 under plain JSON scores 100% at 70 parallel
  calls, 75% at 72 calls, **zero** at 100 calls (not degraded — the model stops emitting calls
  entirely). Not universal though: GPT-5.6 Sol holds 100% under JSON all the way to 100 calls — the
  cliff is per-vendor serialization behavior, not a property of JSON itself.
- Chaining (2-20 sequential calls, weighted long): code mode roughly halves wall-clock time for
  13/14 models (0.32x-0.96x of JSON baseline). Advantage scales with depth — no gap at short chains,
  an 18.8-point gap at chain length >=12.
- **Token cost crossover at ~26 tools.** Below 26 tools, JSON is cheaper (code mode's system prompt
  carries the whole stub module as prose). Above 26, JSON grows linearly with tool count while code
  mode barely moves (30 tools: 3559 vs 3380 tokens; 48 tools: 5097 vs 3535).

## The real failure mode — and why it matters for anything using this local model

3 of 14 models did not just fail to improve, they collapsed: GPT-4o -26.9 points, GPT-4.1 -19.8,
GPT-5.4 Mini -24.3. GPT-4.1 alone: 98.1% under JSON -> 40.4% under code on chaining, a 57-point
drop. **Root cause: these specific models write a literal backslash+`n` where a real newline
belongs, in otherwise-correct Python.** The subprocess sees a syntax error and the script dies
before any tool call executes — every multi-line script scores zero. This is a serialization/escaping
defect in those specific models, not a reasoning failure; a smaller/older sibling (GPT-5 Nano) does
NOT make this mistake under the identical system prompt. The paper explicitly declines to explain
why — flagged as outside scope, treated here as a real, unresolved per-model risk.

## Caveats the paper states about itself (worth keeping, not just the headline)

- Benchmark uses echo-return stubs (every function returns its own arguments verbatim) — measures
  argument serialization accuracy, NOT end-to-end tool use with real chained return values.
- Per-condition sample sizes are small (31-52 entries); individual model deltas carry wide
  confidence intervals and should be read as directional, only the aggregate direction is reliable.
- On the macro average across all 14 models, JSON actually wins: 78.6 vs 77.0 for code mode. That
  number is in an appendix, not the abstract. Backing out the 3 broken-escaping models from the
  "+5.5 points under 128-schema context flood" headline claim, the remaining 11 average +0.6, not
  +5.5 — most of the flashy gain is those 3 models recovering from their own bug, not a real uplift.

## Industry timeline (shipped before anyone measured it)

Code Act (ICML 2024, Wang et al.) showed the same effect first. Cloudflare shipped Code Mode
Sept 2025 (Kenton Varda: "models have seen an enormous amount of code, and almost no tool calls").
Anthropic published a workflow going from ~150K tokens (JSON tool defs + intermediate results in
context) to ~2K via code execution — 98.7% cut. Cloudflare's own API (2500+ endpoints, 2M+ tokens
as JSON tools) fits in ~1000 tokens via code mode — 99.9% cut. July 9 2026: OpenAI ships GPT-5.6
(Luna/Terra/Sol) with programmatic tool calling natively in the responses API — and those are
exactly the 3 models with the largest gains in this paper. DeepSeek's own dsh ships a code-mode
runtime among its four modes, same MIT-license harness I ran against strix Halo tonight.

## Relevance to this repo, concrete

1. **llama-rs's `tool_calling.rs`** (foundation landed, not yet wired into `serve.rs`'s handler —
   see pending work list) implements the JSON tool-call convention (` ```tool_call\n{...}\n``` `).
   This paper's crossover point (~26 tools) and the parallel-fan-out ceiling are the concrete
   numbers to check against once real usage patterns exist — GKH itself registers ~60 core verbs
   plus ~22 now-flat-dispatchable plugin verbs (fixed tonight, commit `02de8b01a`), well past the
   26-tool crossover where code mode should win on token cost alone.
2. **GKH's own native-vs-code-block-fallback split**, observed directly in tonight's transcripts:
   most episodes ran in code-block mode (the model writes ` ```python ... k.verb(...) ``` `), which
   IS already programmatic tool calling in spirit — GKH backed into the winning mechanism this
   paper measures, not by design but because `probe_tool_calling_capability()` falls back to it.
   One transcript tonight (`phase2d_verb_registry`, 08:39 run) DID use native JSON tool calls
   instead and immediately hit the exact newline-escaping-class failure this paper documents:
   `NameError: name 'json' is not defined` after the model wrote a bare (non-```python```-fenced)
   JSON blob as if it were a tool call — worth checking whether native mode should stay opt-in
   rather than becoming default, given this paper's evidence that mode choice is a real per-model
   risk, not a strict upgrade.
3. **Token efficiency gap** (GKH ~5.5x more tokens than opencode on identical SWE-bench tasks,
   same model, logged earlier this session) is the same economic question this paper's crossover
   math addresses from a different angle — worth a real audit of which of GKH's episodes are
   JSON-tool-call-shaped vs code-block-shaped, and whether forcing code-block mode consistently
   (rather than the current auto-probe) would close some of that gap.

## What NOT to over-read

The paper's own honest framing: this is not a universal "code mode wins" result. It is "under high
tool count or deep chains, on current-generation models, code mode wins; under ~26 tools with
shallow chains, JSON is cheaper and simpler and better supported, leave it alone." Three shipped
production models have a real, unexplained bug that makes code mode actively worse for them. Route
on tool count and chain depth, not on a blanket policy either way.
