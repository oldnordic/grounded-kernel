# From Prompt to Graph — Distillation

**Source:** Adnan Masood, PhD., "From Prompt to Graph: How the Unit of LLM
Engineering Moved Up the Stack", Aug 2026.
**Saved:** 2026-08-30 for the GKH/memoria/llama-rs stack.

## The model

Five layers, each born from the layer below hitting a reliability ceiling it
couldn't fix from inside: **Prompt** (wording can't inject facts) →
**Context** (retrieval can't run a test suite) → **Harness** (a tool runtime
can't decide when work is done) → **Loop** (recurrence needs verifiers and
stop conditions) → **Graph** (coordination topology). Author's own caveat:
it's concerns-that-accumulate, not a maturity ladder — CAMEL/AutoGen/MetaGPT
shipped 2023, before the 2025 loop wave. A sixth layer (control plane:
registry, identity, budgets, audit across fleets) is emerging in 2026 but
immature.

## Numbers worth keeping

- Agents ≈ 4× chat tokens; multi-agent ≈ 15× (Anthropic production data).
- Reliability compounds multiplicatively: 99%/step → 60% at 50 steps.
- Harness optimization alone: Terminal-Bench 2 pass@1 69.7 → 77.0 (2026
  paper); gains credited to tools/middleware/memory, NOT prompts.
- LLM judges: ~96% true-positive on valid answers but <25% true-negative on
  invalid ones — a generic judge approves nearly everything. (This is why our
  adversarial-review-and-rerun discipline exists.)
- The loop layer matures only where cheap machine verifiers exist — coding
  has compilers/tests; domains without them shouldn't loop.

## Rules that match what we proved this weekend

1. **Build the verifier before the loop.** We did this: the campaign gate
   (parity sha + fitness metric + cargo test) exists precisely so evolve can
   be judged. The incidents (n_ctx 2048, 30s verify timeout, bisect race)
   were all instrument failures discovered because the verifier existed.
2. **Track false-pass rate above every other metric.** Our entire H-phase
   remediation was false-pass elimination (fabricated COMPLETED, sentinel
   hashes, vacuous checks).
3. **Fresh context per iteration + externalized state** — the Ralph/GKH
   evolve pattern (organisms in the evolution log, worktree as state).
4. **Infra failure ≠ task failure** — his retry taxonomy (transport retry =
   harness; semantic re-attempt = loop) is exactly the INFRA_ERROR fix agy
   shipped yesterday.
5. **Graph only when preconditions hold** (independent parallelizable work,
   context isolation, different authority/cost tiers). Our agy/kimi/dsh split
   qualifies: different cost tiers (my expensive tokens vs agy's quota vs
   free local compute) and genuinely independent lanes.
6. **The control-plane sixth layer** — we're building it organically:
   atheneum (registry/memory/audit), the message bus (inter-agent protocol),
   cron/watchers (scheduling), envoy (the intended service). His list of
   control-plane components reads like our atheneum+bus+conductor inventory.

## Where we're ahead of the article

- His loop layer's open question — "judges approve nearly everything" — has
  our answer: the verifier is a compiler/test-suite/bench, never a model.
- His "harness engineering" attribution dispute is irrelevant to us: GKH is
  a working harness with enforced receipts, not a vocabulary entry.
- His sixth layer assumes enterprises with fleets; ours is a two-agent +
  local-model control plane that actually runs.

## Caveats

Vendor-reported numbers flagged as such by the author (Symphony's 500%,
multi-agent 90.2%); the Mem0 misquote correction (real figures: ~10% relative
gain, 92% p95 latency cut) is noted in his "don't repeat these" section.
Long; practitioner-survey-grade evidence, not controlled studies.
