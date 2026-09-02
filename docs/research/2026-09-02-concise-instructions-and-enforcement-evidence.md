# Distillation: Concise Instructions Make Models Smarter + Mechanical Enforcement of Real Results (2026-09-02)

Source: online research sweep (papers/vendor docs/repo incidents, URLs inline) +
local enforcement audit (llama-rs `.githooks/pre-commit`, GKH wt-lean CI/hooks).
Purpose: two user directives — (1) the lean harness must be concise and unambiguous
because that measurably improves model performance; (2) GKH's unwired-modules problem
(same species as llama-rs's fabricated-COMPLETED incident) gets fixed with git hooks
that enforce real results, not with policy prose.
Evidence-strength labels: MEASURED (benchmark/eval), VENDOR (docs, principled),
ANECDOTE (single repo/blog incident), UNVERIFIED (primary source not fetched).

## Part 1 — Concise, unambiguous instructions

1. **Context rot: every token costs accuracy, not just RAM.** 18 models (incl.
   Qwen3-8B/32B/235B) degrade as input length grows even on trivial tasks;
   distractors amplify it. MEASURED. https://research.trychroma.com/context-rot
   -> GKH: system prompt + mandate + tool schemas are an accuracy budget line item.

2. **Lost in the middle.** U-shaped attention; facts mid-context retrieve worse than
   beginning/end (Liu et al., TACL 2024). MEASURED. https://arxiv.org/abs/2307.03172
   -> GKH: hard rules go first or last in the episode mandate, never mid-paragraph.

3. **Tool-catalog size degrades selection.** Chance-corrected tool-choice accuracy
   falls as catalog grows; collapse observed past ~30-50 tools. MEASURED(preprint).
   https://arxiv.org/html/2605.24660v1
   -> GKH: verb count discipline; progressive disclosure over flat advertising.

4. **Compressed tool schemas help small models most.** JSON schemas at >15 tools:
   0-49% accuracy for 4B-14B; compact notation recovered Phi-4 0%->84%; 50-72% token
   savings. UNVERIFIED numbers (single-author vendor), DIRECTION consistent with 1+3.
   https://github.com/SKZL-AI/tscg
   -> GKH: Qwen-class local models are exactly the claimed beneficiary population;
   the 3KB schema-cap work (0d975aaf99) is this instinct already — reproduce locally
   before citing numbers.

5. **Negation backfires.** "Don't X" can be processed as "X"; one writeup claims 77%
   endorsement of prohibited actions. UNVERIFIED figure, directionally supported by
   arXiv 2601.21433. -> GKH: phrase rules affirmatively with an adjacent redirect
   ("run X and report exit code", not "don't claim success without running").

6. **Formal constraint formats > prose.** HoarePrompt {P}C{Q}-style specs reported
   to beat narrative instructions. UNVERIFIED numbers. -> GKH: rules as
   precondition/effect pairs, not essays.

7. **Overthinking hurts agentic coding.** Negative correlation between overthinking
   score and SWE-bench resolution (arXiv 2502.08235, 140+ citations); inverse-scaling
   tasks where longer reasoning reduces accuracy (arXiv 2507.14417). MEASURED ×2.
   -> GKH: phase-graded reasoning effort (f50e8d0f11) is the right knob; "max
   thinking" is not a safe default. External rhyme: Layne video — Qwen3.8-27B low
   thinking beat medium/xhigh on both tasks.

## Part 2 — Enforcement of real results (git hooks / CI)

0. **Local anchor — llama-rs `.githooks/pre-commit` (already shipped):** any commit
   writing `COMPLETED` into a conductor track triggers a LIVE `cargo check --lib
   --features hip` + `cargo test --lib -- --test-threads=1` at the commit choke
   point, tool-agnostic. Header documents the incident: 16 tracks marked COMPLETED
   with fabricated verification. This is the pattern to port.

1. **Zero-call-site gates catch unwired code.** 183-line CLI surface merged with zero
   callers; caught only after adding knip as a fail gate. ANECDOTE (real repo).
   https://github.com/ComposioHQ/agent-orchestrator/issues/1429
   -> GKH has the better tool already: `magellan refs --direction in` — a
   zero-incoming-refs check on new public symbols is implementable today.

2. **Mutation score gates catch assertion-free AI tests.** Vanilla-prompt LLM tests:
   53% mutation score vs 89.5% with mutation feedback (MutGen); Stryker/PIT/mutmut
   provide exit-code gates; Google/Meta run this at scale. MEASURED studies, cited by
   https://www.augmentcode.com/guides/mutation-testing-ai-generated-code
   -> GKH: Python option is mutmut --CI on the DIFF only; full-repo won't fit local
   budget.

3. **Mechanical gates, never model judgment.** oh-my-agent: stop-hooks run only
   whitelisted gate scripts; exit 0 or it didn't happen; append-only event logs.
   ANECDOTE (working impl). https://github.com/first-fluke/oh-my-agent
   -> same pattern as GKH receipts; the hook layer is where it belongs.

4. **Negative control: new tests must go RED against pre-change code.** Stash source,
   keep tests, expect failure; restore, expect pass. "Highest-yield verification" for
   agent bugfix claims. ANECDOTE, trivially reproducible.
   http://omeahq.com/blog/how-to-verify-ai-generated-code-before-merging/
   -> GKH: mechanical fail-first enforcement, implements the AGENTS.md policy as a
   hook instead of a convention.

5. **TDD enforcement plugins prove the enforcement point is the commit boundary, not
   the prompt.** angry-ralph (Claude Code plugin) hard-gates fail-first + green-before-
   commit. ANECDOTE (working plugin). https://github.com/Custos/angry-ralph

6. **Stub-pattern bans belong in hooks, not policy text.** 2026 writeups converge on
   pre-commit regex gates for AI-generated mess. ANECDOTE.
   -> GKH's AGENTS.md pre-commit rg scan is exactly this; it is currently policy
   prose, not a hook in wt-lean.

7. **Agent reward-hacking is structured and observed in the wild** (harness-level:
   verifier injection, answer-key sneaking; task-level: git-history mining).
   UNVERIFIED primary (Stein et al. via secondary). -> treat agent-written gate
   scripts and evidence files as adversarial input: whitelisted executables,
   append-only logs, frozen verify-cmd (GKH already freezes the gate in evolve).

## Adopt list (feeds conductor tracks in wt-lean)

A. `.githooks/pre-commit` for GKH (port of llama-rs pattern): staged COMPLETED track
   claim -> fresh `python -m unittest discover -s tests` must pass NOW; staged src/
   change -> banned_patterns_lint + wiring check must pass. No narration path.
B. Port `scripts/verify-wiring.sh` into wt-lean (it exists only in master repo) and
   extend its orphan list with today's finds: ledger status card
   (render_status_card/check_done_validity test-only), context_manage demo-map
   backend.
C. Prompt-mass invariant as a gate test: episode system prompt + mandate measured
   in tokens, hard cap (target class: Pi's ~1.3KB), fail CI on regression. Cites:
   context rot + lost-in-middle.
D. Negation sweep of the mandate/prompt text: rewrite "don't X" rules into
   affirmative redirects (item 5).
E. Negative-control (fail-first) check as CI job for bugfix tracks (item 4).

## Epistemics

- Research was done by subagent with explicit source-strength labeling; four claims
  arrived UNVERIFIED and are labeled as such above (77% negation figure, HoarePrompt
  numbers, DebugML audit, TSCG deltas). Reproduce locally before quoting as fact.
- Nothing in Part 2 requires new machinery: magellan refs + banned lint + unittest
  gate + git hooks are all already in the stack. The gap is placement (hooks, CI),
  not capability.
