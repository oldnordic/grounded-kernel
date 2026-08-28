# Honesty Remediation Spec — GKH Adversarial Audit 2026-08-28

Status: ACTIVE
Origin: adversarial audit of grounded-kernel at HEAD `3d75609953`, stored as
atheneum discovery `1007801`. All findings below were re-verified by
orchestrator-run commands, not subagent claims.

## One-line

Repair every site where GKH fabricates, swallows, or misroutes evidence —
the honesty pillar must hold inside the kernel before it can be enforced
on models.

## Strict rules (absolute, inherited from AGENTS.md)

- No stubs, no `TODO`/`FIXME`/`HACK`/`XXX`, no placeholders, no skeletons,
  no scaffolding, no "for now", no "temporary", no hardcoded returns
  masquerading as implementations.
- No `NotImplementedError`, no `pass`-only or `...`-only function bodies.
- Fixes are minimal and complete: implement properly or reduce scope.
- Every claim in the phase receipt cites a command actually run.

## Pre-registered bars

A phase is DONE only when:

1. **Fail-first evidence exists**: the new/updated test was run against the
   unfixed code and failed for the stated reason (output pasted in the
   CHANGELOG receipt), then passes after the fix.
2. **Gate green**: `.venv/bin/python -m unittest discover -s tests` →
   `OK` (skips allowed, failures/errors = 0).
3. **Banned-pattern scan clean on touched files**:
   ```bash
   rg -n 'TODO|FIXME|HACK|XXX|for now|placeholder|scaffold|NotImplementedError' \
     src/grounded_kernel tests/
   ```
   (Only pre-existing detector pattern-data hits may remain; each must be
   justified in the receipt.)
4. **Changelog receipt appended** (format below) with real
   `git diff --numstat` output — files modified, lines added, lines removed.

Verdicts per phase: exactly `PASS` / `FAIL` / `INCONCLUSIVE`.

## Findings and mandated fixes

### F1 — CRITICAL: `gkh evolve` fabricates verdict and exit code
- Site: `src/grounded_kernel/cli.py:603-605`;
  providers `src/grounded_kernel/evolution/supervisor.py:754` (`evolve_solution`)
  and `:940` (`evolve_solution_forever`).
- Defect: `res.get("status", "COMPLETED")`; no return dict contains a
  `status` key, so every campaign prints `COMPLETED` and exits 0.
- Fix:
  - `evolve_solution` returns explicit `"status"`:
    `"RESOLVED"` iff `resolved_flag`, else `"UNRESOLVED"`.
  - `evolve_solution_forever` returns explicit `"status"`:
    `"RESOLVED"` iff a solution was accepted,
    `"STOPPED_BY_SIGNAL"` iff `stopped_by_signal`,
    else `"ITERATION_LIMIT"`.
  - `cli.py` reads `res["status"]` (no default — a missing key must raise,
    not fabricate), prints the real value, exits 0 iff `"RESOLVED"`, else 1.

### F2 — CRITICAL: test gate red at HEAD (2 failures)
- F2a `tests/test_plugins.py:95-97`: `TestPluginLazyLoad.setUp` deletes
  `grounded_kernel.plugins.*` entries from `sys.modules` but leaves the
  attribute on the parent package, orphaning module objects; downstream
  `patch("grounded_kernel.plugins.memoria._bridge")` in
  `tests/test_uncertified_math.py:66` then patches a *different* module
  object than the test imports. Order-dependent failure.
  - Fix: `setUp` must also `delattr` each plugin name present on the
    `grounded_kernel.plugins` package object (and restore in `tearDown`),
    so re-import and patch target resolve to the same module object.
- F2b `tests/test_plugins.py:128-137` (`test_flat_verb_dispatches...`):
  asserts a certified calc result against hardcoded
  `/home/feanor/Projects/memoria/target/release/phase35_bridge`
  (`plugins/memoria.py:22`), absent on this machine, with no skip guard.
  - Fix: add `@unittest.skipUnless(os.path.exists(_DEFAULT_BRIDGE), ...)`
    following the existing `needs_magellan_db` pattern
    (`tests/test_spawn.py:26`); inside the test, assert the honest-
    unavailability payload when the bridge is absent is already covered by
    `test_uncertified_math` — do not duplicate.

### F3 — HIGH: direct sqlite3 I/O against atheneum's DB
- Sites: `kernel.py:2522-2543` (default `archive_db_path` =
  `self._atheneum_db`), `evolution/dream.py:108-135`, `context_graph.py:138,
  360-434` (`CREATE TABLE` / `INSERT OR REPLACE` of GKH-private
  `thread_nodes_archive` etc. inside atheneum's memory DB).
- Defect: violates repo rule "NEVER query atheneum's SQLite DB directly"
  and pollutes a DB held open by envoy/atheneum-mcp.
- Fix: GKH-private archive tables live in a GKH-owned database. Default
  archive path becomes `<cwd>/.gkh/archive.db` (created if missing).
  The explicit `archive_db_path` parameter remains for callers who
  deliberately override. No migration of legacy rows: legacy tables in
  atheneum.db are abandoned in place (read nothing, write nothing there);
  a note is added to CHANGELOG. Rationale: abandoning is honest; silently
  rewriting atheneum's file is not.

### F4 — HIGH: fabricated token split in "immutable" efficiency receipts
- Site: `src/grounded_kernel/efficiency.py:318-321` — invents an 80/20
  prompt/completion split when per-direction data is missing. The file's
  own rule (line 21): "Never estimate".
- Fix: when per-direction columns are absent, `prompt_tokens` and
  `completion_tokens` are `None`; `EfficiencyReceipt` carries
  `token_split_available: bool`; `completion_share` and
  `prompt_mass_per_turn` are `None` and `format_efficiency_report` prints
  `unavailable` for those fields. No invented numbers anywhere in a receipt.

### F5 — HIGH: binary DBs break elitism restore
- Site: `supervisor.py:44-53` (`_diff_workspace` exclusion list misses
  `*.db`, `*.db-shm`, `*.db-wal`, `.gkh/`) and `:737-749` (`git apply`
  failure only prints a warning and continues on a wrong workspace).
- Fix: extend the exclusion list with `*.db`, `*.db-shm`, `*.db-wal`,
  `.gkh/`. When the elitism `git apply` of `best_organism.patch_diff`
  fails, the campaign terminates with status `"ELITISM_RESTORE_FAILED"`
  instead of continuing on a corrupted workspace.

### F6 — MEDIUM: sentinel commit hash `0000000` in audit ledger
- Site: `supervisor.py:348-362` (`git_get_head_commit`), writers at
  `:894`, `:910` into `results.tsv`.
- Fix: `git_get_head_commit` returns `Optional[str]` (`None` on any
  failure); `results.tsv` writers record the literal string `unknown`
  when `None`. `0000000` never appears in the ledger again.

### F7 — MEDIUM: corrupt track metadata silently becomes READY
- Site: `queue.py:125-134` (`read_track_metadata`).
- Fix: parse failure yields `TrackMetadata(slug=slug, status="ERROR")`;
  `compute_execution_order` and any READY-selection path exclude
  `ERROR` tracks; the queue report lists them under a `### Error Tracks`
  section naming the track and the parse error.

### F8 — MEDIUM: atheneum CLI failures swallowed in rule-graph seeding
- Sites: `rules.py:299-307`, `:317-325` — bare `except Exception: pass`.
- Fix: on failure, record `{"source": "atheneum search|discoveries",
  "error": str(e)}` into a `seed_errors` list carried on the returned
  rule-graph payload; empty candidate sets with non-empty `seed_errors`
  must be distinguishable from a genuinely empty knowledge base.

### F9 — MEDIUM (systemic): raw `subprocess` outside the receipts layer
- Inventory (audit-verified): `audit.py:137,152,166,180`; `qa.py:243,255,
  288` (`shell=True` on `manifest.verify_cmd`); `pipeline.py:120`
  (`shell=True`), `199-208, 264, 268, 316, 392`; `kernel.py:2377`;
  `cli.py:146-147`; `evolution/supervisor.py` (12 sites);
  `opencode_eval.py:89`; `swebench_runner.py:54,57,63,98,143,148,193,215`;
  `swebench_batch_eval.py:97,122,231`.
- Fix: route every site through `receipts.run_command` (or `ctx.run` where
  a ctx exists) so `provenance.commands` is complete and `k.rerun` can
  replay. `shell=True` sites are converted to argv lists; where a shell is
  genuinely required, the receipt must record that fact explicitly.
- This is the largest phase; it is split per file in the plan. Sites whose
  conversion would change behavior get converted last, with the behavior
  delta stated in the receipt.

### F10 — LOW: dead code
- `swebench_runner.py:72,130` (`run_gkh_swebench_task`,
  `run_opencode_swebench_task`): zero call sites → delete.
- `run_test_prop.py` (repo root): ad-hoc debug harness → delete.

### F11 — LOW: verdict vocabulary drift
- `kernel.py:2461` and `evolution/gate.py:30` use
  `accepted/rejected/ACCEPTED/REJECTED/QUARANTINED` in fields named
  `verdict`; the repo rule reserves `PASS`/`FAIL`/`INCONCLUSIVE`.
- Decision: the rule governs QA/audit verdicts (which conform:
  `qa.py:24-27`). Gate/evolution decisions are a separate domain.
  Fix is documentation only: rename the AGENTS.md rule to "QA and audit
  verdicts are exactly PASS / FAIL / INCONCLUSIVE; evolutionary gate
  decisions use ACCEPTED / REJECTED / QUARANTINED" — no code churn.

## Non-goals

- No refactoring beyond the finding sites.
- No behavior changes to verb payloads except the honesty fields above.
- No reclassification of the ~84 benign `except: pass` sites beyond F7/F8.
- No changes to `rust/`.

## Changelog receipt format (mandatory per phase)

Append to `CHANGELOG.md` under `## [Unreleased]` → `### Changed / Fixed`,
then a receipt block:

```text
### Receipt — Phase H<n>
Gate: .venv/bin/python -m unittest discover -s tests → <Ran N / OK|FAILED>
Fail-first: <test id>: <one-line failure evidence before fix>
Banned-pattern scan: <clean | hits + justification>
Files (git diff --numstat <base>..HEAD):
<added>  <removed>  <path>
...
```

Lines added/removed must come from the command output, never from memory.
