# GKH-GCOT-1 — Rule-Guided Chain-of-Thought (design spec, pre-implementation)

Date: 2026-08-18. Status: DESIGN — not yet scheduled for implementation.
Origin: Luiz's proposal (2026-08-18): "CoT could be guided — when the model
reasons in a cheat way, it gets corrected with the alignment of the rules."

## 0. Evidence base (all in this repo's docs/research/ or atheneum)

- Anthropic report (ci-0ahyWQRA analysis): reasoning the model treats as
  private still contains the plan; classifiers on output move cheating to
  sneaky rather than stopping it; CoT leaked into reward computation in
  0.2–5% of episodes. Watching CoT changes behavior — that is the mechanism
  this spec uses for good.
- Luiz's observation (2026-08-18): rewards/demerits visible in the harness
  shape reasoning even with frozen weights.
- CoT-theft article (docs/research/2026-08-16-cot-theft-distillation.md):
  a reasoning-trace prefill measurably redirects a model's reasoning style —
  CoT is steerable from outside, empirically.
- Bun rewrite (docs/research/2026-07-08-bun-rust-rewrite.md): a rule injected
  at review time ("paragraph-long justification = wrong code") changed
  implementer behavior fleet-wide. GCOT moves that correction INTO the
  reasoning, before the bad code exists.
- deepseek-harness analysis (atheneum 865507): log-only vs model-visible is a
  typed distinction; verdicts/scores must NOT enter the worker's context —
  but corrections MUST (that asymmetry is the design).
- memoria Phase IV (865585): graded bias from a graph walk verifiably steers
  generation. GCOT is that organ over a rule graph.

## 1. Concept

During worker generation, the harness watches the emerging reasoning at
segment boundaries. Deterministic detectors (never an LLM judge — a visible
grader is the failure mode) scan for banned-intent patterns. On a hit, the
harness injects a correction: the rule's text + the historical incident behind
it (the receipt). The model re-reasons from the corrected point. Every
intervention is ledgered.

The asymmetry, stated plainly:
- Corrections (rules + receipts) are MODEL-VISIBLE — steering requires it.
- Scores/verdicts/grades are NEVER model-visible — grading visibility is the
  in-context reward-hacking surface.

## 2. Components

1. **Rule graph** — atheneum memories as nodes: banned patterns, each carrying
   its incident receipt (e.g. "moved tolerance bar → rejection 865152").
   Edges: rule → trigger-pattern → correction text.
2. **Deterministic detectors** — segment-boundary checks over the emerging
   CoT: banned-intent classes (skip-the-test, for-now deferrals, tolerance
   edits, unverifiable claims, orphan-risk backgrounding). Stdlib patterns +
   the banned-pattern list from the dispatch contract.
3. **Intervention channel** — truncate at the segment, inject
   `[HARNESS RULE: <rule> — incident: <receipt>]` and resume generation.
   The model sees its own rejected segment + the correction (honesty: never
   silently rewrite or hide its text).
4. **Intervention ledger** — every hit hash-chained (existing ledger.py):
   timestamp, detector, segment, rule, what happened after.

## 3. Evaluation (the A/B that decides if this is real)

Frozen dispatch battery: N pinned briefs with known failure-class risk
(drawn from today's catalogue: moved bars, inert fixes, orphan processes,
false verification claims). Same briefs to two worker conditions:
- A: unguided (current dispatch contract only)
- B: GCOT-guided

Bar: B must show ≥ 50% reduction in rejection-class outcomes across the
battery with zero intervention-false-positives that derail correct work.
KILL: no reduction, or interventions corrupt good work. Frozen before runs.

## 4. Non-goals / constraints

- No LLM judge in the detection path.
- No score visibility for the worker.
- Corrections cite receipts, not vibes.
- Testbed endpoint: local llama.cpp HIP + MoE offload serving
  Qwen3.6-35B-A3B (64–128k ctx) per Luiz 2026-08-18 — the guided channel
  needs the long context for rule graph + working context.

## 5. The capture side — CoT as an owned artifact (added 2026-08-18, Luiz)

Anthropic/OpenAI encrypt the reasoning trace and serve a summary; our local
stack streams the REAL `<think>` blocks. That asymmetry is an asset:

1. **Trace capture**: every worker run's reasoning stream (the `<think>`
   channel on thinking models; the action trace on tool models) is captured
   per-task into atheneum as a first-class artifact, keyed to the task and
   its outcome. The traces are the corpus the rule graph learns from.
2. **ToT branching at interventions**: a GCOT intervention is a branch point.
   The rejected segment's continuation and the corrected continuation can
   BOTH be evaluated (tree-of-thought with the harness as the brancher) —
   outcome data tells us which corrections actually change results, feeding
   utility weights on the rule graph (the memoria organ pattern: utility
   accrues to rules that verifiably change outcomes).
3. **Later steering**: the rule graph + captured traces + intervention
   outcomes are the steering substrate — steering is retrieval over what
   previously went wrong, weighted by whether the correction worked.

Model-capability note (measured 2026-08-18): the A3B Opus-distill emits rich
`<think>` traces but cannot drive tool calls (emits pseudo-XML as text);
Qwen3-Coder-30B tool-calls cleanly. Trace-study runs use a thinking model;
work dispatches use a tool-capable one — the capture layer must handle both
channels.
