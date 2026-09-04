# Per-Phase LLM Routing (Local Mutator / Frontier Reviewer)

## Context

Real, current architecture (confirmed 2026-09-04 by direct code read):
`src/grounded_kernel/llm.py`'s `complete()` reads `GKH_LLM_BASE_URL`/
`GKH_LLM_API_KEY`/`GKH_LLM_MODEL` from process env, globally, for every
call site in the codebase — no per-call override exists anywhere in the
real chain. Confirmed: `src/grounded_kernel/driver.py:1093`'s
`run_agent_loop()` (the real, high-volume mutator generation call,
invoked from `supervisor.py:748` once per real "generation" attempt in
the evolve-forever loop) has no `model`/`base_url`/`api_key` parameter.
`src/grounded_kernel/evolution/reviewer.py`'s `review_candidate_artifacts()`
DOES accept a `model: Optional[str] = None` kwarg (real, from tonight's
own Phase 5 work) but it is currently unused/dead — `complete()` itself
ignores any caller-supplied model and only reads the global env var.

Real, already-measured context: GKH burns 4-6.4x more tokens than opencode
for comparable task quality (prior session finding). Real, user-stated
motivation for this track: not a $-cost optimization, but a **5-hour
rolling rate-limit window** problem shared by essentially every frontier
API vendor today — a "maximum plan" subscription doesn't change the
window. The real goal: route the high-VOLUME mutator generation loop
(many retries/attempts per real candidate, cheap-per-call reasoning
needed) to a real, local, unmetered model (no rate-limit window
pressure — user already runs lfm2.5:8b via ollama for exactly this
class of task), and reserve a real, quota-limited frontier API (the
user's own Kimi K3, real OpenAI-chat-completions-compatible per common
provider convention, though the EXACT real endpoint/quirks are not yet
verified in this codebase and should be confirmed, not assumed) for the
FEW, high-value reasoning calls — the Phase 5 reviewer gate, and
possibly the director/investigator phases if they turn out to also
benefit from stronger reasoning (real, needs checking, don't assume
which phases matter without reading the real code).

## Goal

Real, config-driven per-phase LLM routing:

1. `complete()` (and `guided_complete()` if it has the same pattern —
   check) gains a real, explicit optional override path: accept
   `base_url`/`api_key`/`model` as real function parameters, falling back
   to the existing global env vars when not passed (100% backward
   compatible — existing single-model setups keep working unchanged).
2. Introduce a real, named-phase env-var convention, e.g.
   `GKH_LLM_MUTATOR_BASE_URL`/`_API_KEY`/`_MODEL` and
   `GKH_LLM_REVIEWER_BASE_URL`/`_API_KEY`/`_MODEL` (exact naming: check
   this codebase's existing conventions for multi-value config before
   inventing new ones — is there a real, established pattern elsewhere in
   GKH for per-subsystem config, follow it if so). Each real phase call
   site (mutator's `run_agent_loop`, the reviewer gate's
   `review_candidate_artifacts()`, and any other real phase found to be
   in-scope) reads its OWN real phase-specific env vars first, falling
   back to the global `GKH_LLM_*` vars if the phase-specific ones aren't
   set (so a user who only sets the global vars still gets today's
   single-model behavior unchanged).
3. Real, honest investigation first: does `director`/`investigator`
   (whatever those real phases are called in this codebase — read
   `pipeline.py`'s real phase sequence, established tonight as
   DIRECTOR -> INVESTIGATOR -> MUTATOR -> QA) make their own real LLM
   calls, and if so, should they route like the mutator (volume, local)
   or like the reviewer (reasoning, frontier)? Real, grounded answer
   required, not assumed either way.

## Non-goals

No attempt to verify Kimi K3's exact real API compatibility/endpoint in
this track — that's the user's own real config value to supply later,
this track only needs to make the ROUTING mechanism real and working, not
validate one specific vendor. No change to the actual mutator/reviewer
LOGIC, only which LLM endpoint/model each phase's real call uses.
