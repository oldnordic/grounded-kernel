# DeepSeek Harness Teardown — Distillation

**Source:** Toni Ramchandani, "Decoding DeepSeek Harness", Aug 22, 2026 —
a teardown of the dsh runtime we drove against the 125B on strix today.
**Saved:** 2026-08-30 for the GKH/memoria/llama-rs stack.

## Core claims

- Agent = Model + Harness; the harness (permissions, lifecycle, state,
  cancellation, retries, sandboxing, context, persistence, observability) is
  where the real engineering lives. The first hundred lines are easy; the
  next several thousand are the system.
- dsh's Cordis = microkernel for agents: capabilities are plugins
  contributing services/events/effects to a shared context, with lifecycle
  management (registration is an effect that unwinds cleanly).
- A turn ≠ a model call: a turn contains steps (model request + tool
  executions). An agent is a TRAJECTORY, not a completion.
- Tool execution is a governed pipeline: pre-execution policy → approval →
  monotonic guards (final denials can't be un-denied) → execution →
  post-execution normalization → recorded result.
- Capability seams: consumer → service contract → provider; the execution
  environment (local/sandboxed/remote) is a composition choice.
- Session log as flight recorder: append-only event sourcing; model-visible
  history is DERIVED from the durable record — replay/fork/resume come free.
- The harness is part of the benchmark: Model A + Harness A vs Model B +
  Harness B; dsh ships a Minimal two-tool mode for controlled model eval.
- Code Mode: the model writes programs that call tools THROUGH the same
  governed boundary — "different orchestration, same capability boundary."
- Endgame: "as models become easier to replace, the harness becomes the
  architecture that remains."

## Stated costs (author is honest)

Cognitive complexity (debugging becomes graph reasoning), configuration as
executable architecture, plugin trust (extensibility ≠ security),
overengineering risk for simple tasks, developer-preview API instability.

## Mappings to our stack (kimi)

- **GKH is our harness** — and its codeblock mode (model writes Python
  against the ~10-verb connector API, per the parked kernel-harness spec) IS
  dsh's Code Mode, native since day one. dsh added it as a mode; GKH was
  born as it.
- **Final guards whose denials can't be undone** == our frozen-gate /
  stage-check refusals (QA gate, mutator refusal paths).
- **Session log as flight recorder** == atheneum sessions + receipts; our
  version additionally carries hashes (theirs is events; ours is events with
  proof).
- **"Harness is part of the benchmark"** == today's A/B method: GKH vs dsh
  on the same endpoint/model. The article validates the methodology we used.
- **Capability seams** == GKH's plugin contract (manifest/VERBS/ctx.run);
  llama-rs serve is a model provider behind the OpenAI-compatible seam both
  harnesses share.
- **The Minimal-mode insight** cuts at our stack: controlled-benchmark
  harness surface is the honest way to compare models — relevant to any
  future 35B-vs-125B llama.rs evaluation.

## Caveats

Vendor-adjacent enthusiasm moderated by the author's own cost section; the
repo is developer-preview (breaking changes expected). Architecture analysis,
not benchmark.
