# Can an AI Learn the Planning Algorithm? Part 4: Learning to Plan — Distillation

**Source:** Malcolm Lett, AI Advances, Aug 2026 (series finale; parts 1–3 cover
algorithmic learning, real-world RL, the biological perspective).
**Saved:** 2026-08-30 for the GKH/memoria/llama-rs stack.

## Core thesis

Deliberative agents produce *cognitive state trajectories*; meta-management
monitors and controls those trajectories. Infinite regress (meta-meta-layers)
is avoided by **auto-meta-management**: the first-order system learns to
meta-manage itself, via a feedback loop that turns a summary of its own
cognitive state into a first-class sensory input.

## The re-categorization (the part that survives)

Reactive/deliberative is not a mechanism distinction — it's emergent.
Model-free, model-based, SR, episodic, Pavlovian, reflexive control are
*strategies applicable to any target* (overt action, cognition, or
meta-management itself). Model-free can be deliberative (cached problem-
solving); model-based can be reactive (automatic prediction). The practical
proposal: build the union of low-level **primitives** (reward/value/transition
models, fast gradient planning, successor features, episodic associative
memory, search factors), and let a meta-controller *learn the orchestration*
— high-level strategies emerge rather than being hand-built.

## Meta-management operations (concrete list)

Weight updates (reflexive meta-management), reward/value re-evaluation,
dynamic objective functions, input replay control (goal re-injection per
step), bounded-resource control (cost/accuracy tradeoffs), feelings of
knowing (fast familiarity + slow retrieval + observer), error explanation,
counterfactual reasoning/hindsight/regret, allostatic pre-allocation
(prepare resources for anticipated workloads).

## Disruptive meta-management (the hard problem)

Second-order processing has a side-effect problem: while you meta-manage,
the state you were managing has moved (the fork-in-the-road analogy).
Solutions ranked by the author: task-switching with recallable working-memory
state, or **temporal hierarchy** — do meta-management off-peak (preemptive /
post-hoc) instead of mid-deliberation. Active immediate meta-management is
reserved for "something completely unexpected" emergencies.

## Pyramid of Reactivity

Prefer the least disruptive processing that suffices: automatized model-free
behavior at the wide base (frequent, cheap), habituated heuristics above,
model-based deliberation higher, active meta-management at the tip (rare,
expensive). Humans pick faster/less-accurate strategies when stakes are low
or time is short — the brain continuously solves a meta-optimization of cost
vs accuracy.

## Latent space shaping for planning

Smooth/straighten/linearize state representations so planning approximates
greedy descent: domain-agnostic temporally-smoothed latents → task-
conditioned value spaces (fast to learn, task-agnostic similarity kernel) →
fast-learned value metrics. Fast-MB plans locally; slow-MB orchestrates.

## What it maps to in our stack (kimi's notes)

- **Pyramid of Reactivity == our cost cascade**: 2-bit router (microseconds,
  constant) → pathseeker exact skip (free on hit) → dflash2 draft (cheap)
  → plain decode (the floor). The article gives the cognitive-science
  justification for the cascade we already built.
- **Meta-management feedback loop == GKH supervisor**: the driver loop's
  trajectory is observed and controlled (circuit breaker, stagnation
  detection, terminal diagnostics, adaptive turn budgets). The article's
  "cognitive state as first-class sensory input" is our receipts/telemetry
  made available to the loop itself.
- **Model-free as cached repeated behavior == the BitReuse router**: cached
  intent classification so the deliberative model never spends tokens on it.
- **Task-switching with recallable state == GKH threads**: open_thread /
  close_thread / recall_thread + the archive DB (phase H3) is exactly the
  "recall previous working-memory state on task return" mechanism.
- **Passive post-hoc meta-management == our cron/watch pattern**: review on
  ticks and notifications instead of active polling — the article's
  disruption analysis is the theory behind Luiz's "stop babysitting dsh"
  lesson (active immediate meta-management burned agy's quota).
- **Input replay / goal re-injection == GKH's mandate injection** (the
  driver re-injects the task goal each turn — the article names this as a
  convergence requirement from algorithmic learning theory).
- **The open problem the author flags — "arbitrarily queryable models" of
  self — is atheneum's job**: the queryable self-model (memory graph,
  decision chains, session traces) is what he says connectionist AI lacks.
  GKH has one. Worth a closer read of whether atheneum answers it.

## Caveats

Speculative throughout (author says so); no implementation, no benchmarks.
Value is architectural direction, not evidence. Parts 1–3 referenced but not
saved locally — only this part is.
