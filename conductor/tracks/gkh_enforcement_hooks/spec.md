# Track: gkh_enforcement_hooks — git-level real-results gates

**Status:** COMPLETED 2026-09-02 (hooks live in both repos, fail-first verified;
the full gate runs at commit time by design — current gate state:
`Ran 705 tests / OK (skipped=2)`)
**Date:** 2026-09-02 · **Owner:** kimi

## What landed

- `grounded-kernel-wt-lean/.githooks/pre-commit` + `core.hooksPath=.githooks`
- `gkh-rust/.githooks/pre-commit` + `core.hooksPath=.githooks`

Both are ports of the llama-rs `.githooks/pre-commit` contract
(verification at the commit choke point, tool-agnostic), tiered:

- **Tier 1a** — empty/whitespace-only staged source modules blocked
  (gkh-rust 2026-09-02 audit class: zero-byte backend_hip.rs et al.).
- **Tier 1b** — staged production source: banned-pattern lint + wiring tier
  (GKH-py, sub-second) / banned macros + `cargo check -j 4` (gkh-rust).
- **Tier 2** — staged conductor track marked COMPLETED: full gate runs NOW
  (unittest discover / cargo check + cargo test --lib -- --test-threads=1).
  Narration cannot satisfy it.

## Self-evolve tie-in

`supervisor.git_commit_candidate` (supervisor.py:446-455, verified 2026-09-02)
uses plain `git commit` — no `--no-verify` — so campaign keep commits pass through
the hook automatically. Fast tiers only (sub-second) unless a campaign stages a
COMPLETED claim, in which case the full gate firing is intentional friction.

## Fail-first evidence (scratch clones, 2026-09-02)

- wt-lean trap: empty `src/grounded_kernel/empty_trap.py` → BLOCKED.
- wt-lean trap: `TODO` marker in staged src → banned-pattern lint → BLOCKED.
- wt-lean trap: conductor track `Status: COMPLETED` staged with broken env →
  full gate ran and BLOCKED (message: set PENDING_VERIFICATION).
- wt-lean positive: docs-only commit → allowed.
- gkh-rust trap: zero-byte `.rs` → BLOCKED; `todo!()` → BLOCKED.
- gkh-rust positive: real 1-line module → allowed after real `cargo check` green.
- False positive caught and fixed during verification: line-count threshold
  blocked a valid 1-line module; rule is now whitespace-empty only.

## Not done / next

- The hook is local to each clone (core.hooksPath is repo-local config).
  Developers/agents get it automatically because `.githooks/` is versioned, but
  hooksPath must be set per clone (`git config core.hooksPath .githooks`) —
  document in README/AGENTS.md on commit.
- verify-wiring.sh port into wt-lean + orphan-list extension (ledger card,
  context_manage demo backend) remains open — see distillation adopt-list B
  (docs/research/2026-09-02-concise-instructions-and-enforcement-evidence.md).
