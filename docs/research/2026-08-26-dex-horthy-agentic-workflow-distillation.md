# Dex Horthy (HumanLayer) — Agentic Engineering Workflow Distillation

**Source:** Video, youtube `xgkjtF89-44` (David Andre podcast, "Ex-NASA dev reveals his Agentic Engineering Workflow"); Dex Horthy, HumanLayer, coined "context engineering" (12-Factor Agents, March 2025).
**Date:** distilled 2026-08-26 from full transcript (`2026-08-26-dex-horthy-agentic-workflow-transcript.txt`, same directory).

## 1. The 4-stage alignment workflow (his "program design" system)

1. **Product**: what user problem, how is it measured. Amazon method: *write the blog post before building the feature*. HTML mockups for every relevant view. No tech, no schema — what does the user see.
2. **System architecture**: services, endpoints, tables, query outlines. For teams: whoever would review the PR reviews this.
3. **Program design** (the part most people skip): before the agent cooks, decide the things it would decide badly — call stack, file placement, types, method signatures (not implementation). Key economics: these sessions are **context-light** (~43k tokens for many decisions) — you get the most model intelligence per token; "once the model has written thousands of lines, it's harder to change — you're deep in a context window, biased by what the model chose." Dylan Mulroy (Cloudflare): plans end with "here's what the tests will look like, here's the call stack."
4. **Vertical slices** (tracer bullets, Matt Pocock): models love building horizontally (all DB, then all services, then all API — nothing testable until the end). Force end-to-end thin slice first, then add logic, then business cases. "I have never seen a model do this without a human telling it the order." Re-steer early when it's cheap.

**GKH mapping:** Director ≈ stages 1-2 (spec gate), Investigator ≈ stage 3 (targets + call graph), fail-first + small keeps ≈ stage 4 discipline. GAP: our Investigator targets files but doesn't produce an explicit call-stack/types design doc before mutation — candidate pipeline enhancement.

## 2. Measurable output = backpressure

"If you can tell it a measurable output, the agent will move mountains for you." LLM-as-judge is fine, but a number tied to the outcome (conversion, tok/s, val_bpb) is "crazy powerful." = our frozen verify_cmd + fitness functions + the karpathy/autoresearch discipline.

## 3. The RL argument — why models write slop (the core of the talk)

- SWE-bench-class RL has **no penalty for bad design** — pass the hidden tests, get the point. "If a model gets 99% on SWE-bench I don't care — it's not penalized for slop."
- **Maintainability has no fast oracle.** Test-pass verifies in seconds and scales to millions of RL loops; the cost of bad architecture is measured in weeks/months and can't be backpropagated.
- "If the model knew what good code looked like, it would write it in the first place" — model-judges-code raises the floor but can't beat that ceiling.
- **GKH validation:** our simplicity penalty + complexity-delta rejection + QA teeth are exactly a slop tax — we bolted on the oracle benchmarks lack.

## 4. Cognition's new benchmark mechanics (steal-worthy)

- LLM judge compares model patch vs human golden patch for **functional equivalence** (not just test-shape match).
- Per-language **quality rules** judged thumbs up/down (taste → numbers).
- **Test-teeth check: remove the model's patch, run its new tests against pre-patch code — if they don't fail, the tests test nothing.** This is our fail-first invariant, independently formalized by an industry lab.
- **Sequential-feature benchmark**: 20 features fed one at a time, model can't see ahead — measures whether the codebase stays *changeable*, not just solvable. Closest existing shape to a GKH queue campaign.

## 5. Don't stop reading the code

Light-soft factory (never read code) fails: you hit a bug no agent can solve, then spend weeks trudging slop you stopped reading 3 months ago. His odds: this happening is much more likely than models getting good enough in time. Mitigations: agent educates the human (quizzes on current codebase state, mermaid visualizations, deliberate slowdowns when the human loses grip). **For GKH:** Director/QA receipts are the keep-the-human-informed channel; the quiz/visualization idea belongs in the future TUI.

## 6. Context engineering (his canon, 2025→2026 update)

- Own your context window: the only primitive is tokens in/tokens out. Right tokens, not more tokens; no wrong info, no missing info, as small as possible.
- **Deterministic context is free**: hooks that pull state at session start cost CPU, not inference — "save inference for what models are needed for." (Our session-bootstrap/atheneum seed pattern.)
- Everything to **files on disk** — the model is best at read/write/edit/grep/bash; instructions about how to fetch context waste attention. (Our research docs + atheneum-on-disk pattern.)
- **The dumb zone**: ~100-120k tokens (Opus 4.x) — compact into a doc, start a fresh session from it. Training wheels; experienced operators run 200-300k, but "start over and reset" is the fix when it's off rails.
- **Context anxiety** (Calvin French-Owen's exam metaphor): models cut corners and scramble when they sense the window filling — Opus 4.5/Sonnet 4.5 visibly rush and give up. Watch for it in long GKH generations.
- Steering tradeoff: tell the model *how* = higher chance of exactly-what-you-wanted; don't tell = wider outcome distribution, sometimes better than you'd invent. Choose per task.

## 7. The Goal (Goldratt) — bottleneck discipline

- Optimize the bottleneck, not every station. "There are inefficiencies that are not bottlenecks." If the bottleneck is code review, more coding agents don't help.
- Token-maxing (exhaust-the-subscription mentality) is a trap — measure value delivered end-to-end. **= our efficiency receipt: tokens per KEPT mutation, not tokens per generation.**
- His office joke applies to us too: "stop playing with your coding agents and get back to work" — the meta-work must stay subservient to the shipping.

## 8. Repo hygiene for agents

`/docs/adr` (explicit decision records incl. business decisions: "we never break the API schema, we ship /v2") and `/docs/external` (env topology, payment processor setup, test emails — the external world the model can't see). If the model needs it, put it in the repo as markdown.

## One-line verdict for GKH

The industry is converging on GKH's shape (fail-first, quality oracles, measured backpressure, files-on-disk memory); our differentiators remain: self-evolution with keep/discard, tamper-evident receipts, the compaction-mandate fix, and the certified-math oracle. The gaps he names that we share: explicit program-design stage before mutation, and sequential-changeability measurement.
