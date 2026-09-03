# Track Specification: Autonomous Target-Repo Onboarding & Self-Calibration

**Track ID:** `gkh_autonomous_target_onboarding_and_self_calibration`
**Type:** New Feature — Repomap/Registry/Evolution Gate Extension
**Target Repository:** `grounded-kernel`
**Research Source:** User-directed design critique, 2026-09-03, following the
`gkh_kernel_correctness_divergence_gate` track (Phases 1-4, complete). User's
own words: "you are not using GKH or opencode for anything?" followed by "you
still hardcoding stuff, the checks need to be a evolution, if we hardcode, and
keep GKH being piloted by you it will never become a self sufficient harness."

---

## 1. Overview & Objective

**The gap, confirmed by direct source read, not assumed:**

Every real gate parameter added by `gkh_kernel_correctness_divergence_gate`
was hand-derived by a human+LLM investigation session, then hardcoded:

1. `DEFAULT_MAX_ABS_DIFF_THRESHOLD = 0.01` / `DEFAULT_MIN_COSINE_SIMILARITY_THRESHOLD
   = 0.999` (`src/grounded_kernel/evolution/divergence.py`) — real data, but
   the 3 calibration commits (`c033ddf9`, `6bd9f44`, `9abe0c3`) were found by
   a human grepping `llama-rs`'s git log by hand, not discovered by GKH.
2. `kernel_patterns` (`*.cpp,*.cu,*.hip,*.cuh,hip_kernels/*`) — typed by hand
   into `gkh registry add --kernel-patterns` after a human read llama-rs's
   directory layout.
3. `verify_cmd` (`cargo test --lib --features hip -- --test-threads=1`) —
   GKH's own `repomap` plugin (`src/grounded_kernel/plugins/repomap.py`)
   suggested the wrong, incomplete command. Confirmed by direct read of
   `_detect_commands()` (`repomap.py:104-175`): the `cargo` branch
   (`repomap.py:107-108`) unconditionally returns
   `"cargo build", "cargo test --lib", "cargo test --lib"` — no inspection
   of `Cargo.toml`'s `[features]` table, no scan for kernel/GPU source files,
   no knowledge that a repo with HIP/CUDA kernels needs a feature flag and
   (per this project's own hard-won convention) single-threaded test
   execution to avoid VRAM conflicts. A human diagnosed this gap by reading
   `llama-rs/CLAUDE.md` and manually overrode the suggestion via CLI.
4. `DEFAULT_MEMORIA_MODEL` — one hardcoded model path in `divergence.py`, not
   derived per target repo.

**Why this matters**: `gkh_kernel_correctness_divergence_gate` proved the
*enforcement* mechanism is real (a hard gate, real numeric math, no LLM
self-report). But every *parameter* that mechanism runs on required a human
to investigate a specific repo once and hand-patch the answer in. That is a
patched hole, not a learned system — GKH cannot onboard a NEW target repo
without a human+LLM session repeating this same manual investigation. This
directly contradicts the project's own stated goal (GKH constrains the model
with real checks *so it can deliver autonomously* — not so a human keeps
manually re-deriving the checks' own parameters forever).

**Objective**: make repo onboarding (verify_cmd, kernel_patterns) and gate
calibration (divergence thresholds) each a real, repeatable, GKH-driven
process — something `gkh registry add <repo>` and the divergence gate's own
setup step can derive FROM the target repo itself, not something a human
supplies after investigating by hand.

## 2. Requirements & Invariants

1. **`verify_cmd` feature-flag detection** (fixes `repomap.py:107-108`): for
   a Cargo-manifest repo, scan `Cargo.toml`'s `[features]` table for
   GPU-sounding feature names (a real, explicit list — e.g. `hip`, `cuda`,
   `gpu`, `metal`, `vulkan` — do not pattern-match ambiguously on substrings
   that could false-positive on unrelated features). Cross-reference against
   real kernel-file presence in the repo (extensions `.cu`/`.hip`/`.cuh`, or
   a directory literally named `hip_kernels`/`cuda_kernels`/`kernels`). If
   both a matching feature exists AND kernel files are present, the
   suggested `test_cmd`/`verify_cmd_suggested` must include
   `--features <name>`. Separately, if kernel files are detected at all
   (regardless of feature-flag presence), append
   `-- --test-threads=1` to the suggested command — this project's own
   `CLAUDE.md` files (both `llama-rs` and `Memoria`) already document this
   exact convention ("GPU tests must always run single-threaded to prevent
   VRAM conflicts"); GKH should apply its own documented convention to
   targets it onboards, not just to itself.
2. **`kernel_patterns` auto-derivation**: `repomap.py`'s existing
   `_scan_languages()` walk (`repomap.py:62-79`) already walks every file in
   the repo once. Extend it (or add a parallel single-pass scan, do not
   re-walk the tree twice for no reason) to also collect the set of
   kernel-associated extensions/directory names actually PRESENT in the
   repo, and surface that as a `kernel_patterns_suggested` field in
   `map_repo`'s payload. `gkh registry add` should default `kernel_patterns`
   to this suggestion when the human doesn't pass `--kernel-patterns`
   explicitly (explicit human input still wins, matching this project's own
   established "explicit override always wins over auto-derived" pattern
   from the divergence gate's own probe-layer/threshold design).
3. **Autonomous calibration-pair discovery**: given a registered repo with
   `kernel_patterns` set, GKH should be able to mine that repo's OWN git
   history for real candidate known-good/known-bad pairs, rather than
   requiring a human to hand-supply commit hashes (as the
   `gkh_kernel_correctness_divergence_gate` Phase 3 calibration dispatch
   required for `llama-rs`). Candidate signal: a commit whose message
   matches a fix/bugfix pattern (real, existing precedent: this project's
   own commit-message conventions, e.g. `fix(...)`) AND whose diff touches a
   file matching `kernel_patterns`. The commit's parent is the candidate
   "known-bad" state, the commit itself is the candidate "known-good" state.
   This does not need to be perfect — a real, imperfect autonomous
   candidate-finder that a human can review/reject is strictly better than
   requiring a human to originate every candidate from scratch.
4. **Honest, not silent, about what's still unknown.** If `map_repo`/the
   calibration-pair miner can't confidently derive a value (ambiguous
   feature flags, no fix-commit history touching kernel files, an
   unfamiliar manifest format), it must report `UNKNOWN`/empty — matching
   `repomap.py`'s own already-existing "Honest command detection ... zero
   fabrication" design principle (see its own module docstring,
   `repomap.py:6`) — not guess and silently get it wrong the way the
   current cargo branch already does today.
5. **This is additive to `gkh_kernel_correctness_divergence_gate`, not a
   replacement.** The hard-gate enforcement mechanism built in that track
   stays as-is; this track only changes WHERE its parameters come from
   (derived vs. hand-supplied).
6. **Blind external LLM reviewer** (new capability — confirmed real gap:
   `qa.py`'s independent-verification phase is entirely deterministic today,
   `grep -n "llm\|LLM\|prompt" qa.py` returns zero matches; `llm.py` only
   exposes generic `complete()`/`guided_complete()` primitives, no
   review-specific verb exists). Add a new stage between the MUTATOR's
   generation loop and the final QA verdict: a fresh LLM call (same base
   model is acceptable — see the design note below on why "blind" must mean
   structurally unable to act, not merely unaware) that receives ONLY the
   receipted diff, the real test/build output, and the candidate's own
   claimed verdict — NOT the mutation session's reasoning/history/context.
   Its job, grounded directly in real incidents found the same day this
   track was written:
   - Does a claimed test-pass tally match what the pasted log actually
     shows (real incident: `llamars_moe_swiglu_and_down_accum_graph_fusion`
     Phase 1's "2 passed, 0 failed" claim was true only for 2 tests run in
     isolation; the required full single-threaded suite showed
     `1956 passed; 1 failed` — caught only by an external process re-running
     the full suite itself, not by reading the claim).
   - Does a `COMPLETED`/phase-checkpoint claim's plan.md checkbox state
     match what the diff actually implements (real incident: the SAME
     track was separately found marked `COMPLETED` with 0/11 real tasks
     done — caught only by an external agent re-reading plan.md by hand).
   - Does a tool's own auto-suggestion match the project's own documented
     convention (real incident: `repomap.py`'s wrong `verify_cmd`
     suggestion, this same track's Requirement 1).

   **Design note — why "blind" must be structural, not informational**: a
   model instance that KNOWS "I am reviewing GKH, which shares my own
   weights, and I could suggest weakening a gate instead of fixing the real
   bug" has a real, literature-documented self-modification/reward-hacking
   incentive path even with the best intentions in its own stated reasoning
   — and simply not telling it "this is GKH" is weak, because naming
   conventions and code shape (`SupervisorMetaAgent`, `evolve_solution_forever`,
   `MutatorPhase`) can leak the context anyway. The real, robust isolation
   properties (all three required together, not any single one alone):
   - **No write access.** The reviewer call must have zero tool access to
     gate/fitness/QA source files — text in, verdict out, nothing else.
   - **No shared context.** The reviewer's prompt must not include the
     mutation session's own reasoning/conversation — only the receipted
     artifacts (diff, command output, claim) as inert text.
   - **No shared incentive.** The reviewer's own "job" (and any future
     scoring of the reviewer itself) must not be tied to the mutation
     loop's fitness score — it is graded on catching real discrepancies
     between claim and evidence, a different objective than "help this
     candidate's fitness go up."
   - Its verdict is a hard gate — zero, same enforcement shape as
     `anti_cheat_passed`/`divergence_passed` — not a soft score, matching
     this project's own established "hard gate not soft weighted term"
     pattern throughout `gkh_kernel_correctness_divergence_gate`.
7. **Campaign data curation for future model training** (new capability).
   Real, existing infrastructure to REUSE, not duplicate — confirmed by
   direct read of `efficiency.py`'s `compute_efficiency_receipt()`: an
   `organisms` SQLite table (local `evolution_log.db`, falling back to
   `~/.atheneum/evolution_log.db`) already records `task_id`, `fitness`,
   `status`, `reproduction_passed`, `tokens_used`, prompt/completion token
   counts, and recall/mandate/GCoT-intervention telemetry per candidate,
   joined with each campaign directory's `results.tsv` keep/discard
   ledger. **The real gap is that none of this is exported into a stable,
   versioned, ML-training-ready format.** When a campaign finishes
   (resolved, abandoned, or stagnation-terminated — any real terminal
   state, not just a "success"), export a real, clean record per
   candidate: task description, real diff, real test/build output (or a
   digest of it), the deterministic gate verdicts (`anti_cheat_passed`,
   `divergence_passed` where applicable), the new blind reviewer's verdict
   (Requirement 6) and its stated reasoning, the real fitness score, and
   kept-vs-discarded outcome — as JSONL, one record per candidate, into a
   durable, explicitly-versioned schema location (e.g.
   `~/.gkh/training-corpus/<schema_version>/`). This is explicitly
   intended as real training-data fuel for future small specialist models
   (the user's own stated direction: a 2-bit BitReuse model, single
   attention-head router — matches `project_5m_bitreuse_mcp_router` design
   work already underway) — negative examples (rejected candidates, false
   claims the reviewer caught) are exactly as valuable as positive ones for
   that purpose and must be included, not filtered out as "failures."

## 3. Non-Goals

- Rebuilding `repomap.py`'s existing language/manifest detection for
  non-GPU/non-kernel concerns — those already work and are out of scope.
- A fully automatic, human-out-of-the-loop calibration pipeline that commits
  a chosen threshold without any review — Requirement 3 explicitly frames
  this as candidate discovery, not autonomous decision-making; a human (or
  a future, separately-scoped autonomous-approval mechanism) still reviews
  before a derived threshold is trusted for real gating, at least for this
  track's first real version.
- Extending onboarding to non-Cargo build systems' feature-flag equivalents
  (e.g. Python extras, npm optional deps) in this same pass — Requirement 1
  is explicitly scoped to Cargo's `[features]` table, matching every real
  GPU-kernel target repo this project has touched so far (`llama-rs`,
  `Memoria`, `tinypointers`). Extend to other ecosystems only once a real
  target repo needs it.
- A formal, provable guarantee that the blind reviewer (Requirement 6)
  cannot be gamed — that is an open research problem, not something this
  track claims to solve. The three isolation properties (no write access,
  no shared context, no shared incentive) are real, structural mitigations,
  not a proof. Treat the reviewer as a strong additional signal, not an
  infallible one — its own verdict should itself show up in the training
  corpus (Requirement 7) so its own false-positive/false-negative rate is
  visible and improvable over time, not assumed perfect.
- Training a real model on the corpus (Requirement 7) — this track only
  builds the export/curation pipeline. Actually training the 2-bit
  BitReuse / single-attention-head router model is separate, future work,
  gated on "enough data," per the user's own framing.
- Automated schema-version migration for the training-corpus export format
  — start with an explicit version directory (no silent in-place schema
  changes), defer a real migration tool until a second schema version is
  actually needed.

## 4. Open Questions For Implementation

- Exact real list of GPU-sounding feature names to check for (Requirement
  1) — start from what's actually observed across this project's own real
  registered repos (`llama-rs`'s `hip` feature, confirmed via its own
  `Cargo.toml`) rather than a speculative exhaustive list.
- Where the calibration-pair miner (Requirement 3) should live — a new
  `repomap` verb, a new step in the divergence gate's own setup, or a
  separate plugin — read `repomap.py`'s and `divergence.py`'s real module
  boundaries before deciding, don't guess the insertion point.
- Whether `map_repo`'s single-pass file walk (Requirement 2) should also be
  reused to auto-suggest `divergence_model` (which of Memoria's supported
  architectures, if any, the target repo's own reference models might
  match) — real investigation needed, not assumed in scope for this track's
  first version.
- Exact insertion point for the blind reviewer stage (Requirement 6) —
  `supervisor.py`'s generation loop (alongside the existing divergence-gate
  check before line 845) vs. `qa.py`'s independent post-mutation phase, or
  both. Read both real call sites before deciding, matching this track's
  own established practice of grounding insertion points in real code
  rather than guessing.
- Real JSONL schema fields for the training corpus (Requirement 7) — start
  from `organisms` table's real existing columns (confirmed via
  `efficiency.py`) plus `results.tsv`'s real keep/discard format, don't
  invent a schema disconnected from what's already captured.
