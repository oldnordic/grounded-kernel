# grounded-kernel — Agent Instructions

This repo implements GKH (Grounded Kernel Harness). Spec:
`/home/feanor/Projects/.planning/kernel-harness-spec.md`. Read it before
designing anything.

## Hard rules (zero tolerance, inherited from /home/feanor/Projects/AGENTS.md)

- No fakes, stubs, placeholders, or hardcoded returns masquerading as
  implementations. No `TODO`/`FIXME`/`HACK` comments. No "for now".
- Every claim about behavior must be backed by a command you actually ran.
  "Tests pass" means you ran `python -m unittest discover -s tests` (or the
  repo's runner) and read the output.
- Every external command goes through the receipts layer (`receipts.py`)
  — never raw `subprocess` outside it. Provenance is structural, not prose.
- Verdicts in the QA/audit layer are exactly `PASS` / `FAIL` /
  `INCONCLUSIVE` (see `qa.py` `QAVerdict`). The evolutionary gate layer is
  a separate domain: campaign statuses are `RESOLVED` / `UNRESOLVED` /
  `STOPPED_BY_SIGNAL` / `ITERATION_LIMIT` / `ELITISM_RESTORE_FAILED`, and
  gate decisions are `ACCEPTED` / `REJECTED` / `QUARANTINED`. Nothing else.
- NEVER query atheneum's SQLite DB directly — use the `atheneum` CLI
  (binary on PATH) via the plugin pattern in `plugins/atheneum.py`.
- Do not run `git commit`/`git push`. Leave changes in the worktree; the
  parent agent verifies and commits.

## Code patterns to match

- Plugin contract: see `src/grounded_kernel/plugins/__init__.py` and
  `plugins/atheneum.py` — `_MANIFEST`, `manifest()`, `VERBS` dict,
  verb functions taking `(ctx, ...)`, `ctx.run(argv, receipts)`,
  `ctx.respond(payload, receipts, budget)`, honest unavailability payloads.
- Payloads are typed and token-budgeted; tails truncated, full output in
  receipts.
- Tests: `tests/test_*.py` with unittest; every new verb/module gets tests,
  including failure-path tests (missing CLI, bad JSON, honest negative).

## Verification gate (run before claiming done)

```bash
python -m unittest discover -s tests -v
```
