# Honesty Remediation — Phase Implementation Plan

Spec: `docs/honesty_remediation_spec.md` (bars, fix mandates, receipt format).
Every phase: fail-first test → minimal fix → regression/integration tests →
gate → CHANGELOG receipt with `git diff --numstat`. Strict rules from the
spec apply to every diff: no stubs, no TODO/FIXME, no placeholders, no
skeletons, no scaffolding, no "for now".

Gate (all phases): `.venv/bin/python -m unittest discover -s tests`

---

## Phase H0 — Gate green (F2)

**Goal:** 489-test suite back to `OK`; the two HEAD failures fixed at their
root cause.

Steps:
1. Fail-first evidence: already red at HEAD —
   `test_plugins.TestPluginLazyLoad.test_flat_verb_dispatches_to_its_owning_plugin_without_namespacing`
   and `test_uncertified_math.TestUncertifiedMath.test_honest_negatives_abstain_not_violation`.
   Paste the existing failure output into the receipt (no new failure run
   needed; the gate output IS the fail-first evidence).
2. F2a: in `tests/test_plugins.py:95-97` `setUp`, after purging
   `sys.modules`, also delete the plugin attributes from the
   `grounded_kernel.plugins` package object; restore in `tearDown`.
3. New regression test `test_plugins.TestPluginLazyLoad.test_purge_leaves_no_orphaned_modules`:
   purge, then `importlib.import_module("grounded_kernel.plugins.memoria")`
   and `from grounded_kernel.plugins import memoria` must be the identical
   object (`is` assertion).
4. F2b: add `skipUnless(os.path.exists(...))` guard on the bridge-dependent
   test, matching the `needs_magellan_db` pattern.
5. Run gate. Receipt.

**Files:** `tests/test_plugins.py`, possibly `tests/test_uncertified_math.py`.

## Phase H1 — Evolve verdict honesty (F1)

**Goal:** campaign outcome propagates truthfully to the CLI exit code.

Steps:
1. Fail-first: new test `tests/test_evolve_verdict.py` —
   run `evolve_solution` against a mock LLM that never resolves; assert
   `result["status"] == "UNRESOLVED"`. Fails before fix (no such key).
2. Implement spec F1: explicit `status` in both supervisor return dicts;
   `cli.py:603-605` reads `res["status"]` unconditionally, exits 0 iff
   `RESOLVED`.
3. Regression tests: resolved campaign → `RESOLVED`;
   `evolve_solution_forever` signal-stop → `STOPPED_BY_SIGNAL`;
   iteration cap → `ITERATION_LIMIT`.
4. Integration test: invoke `cli.main(["evolve", ...])` with mock LLM on an
   unresolved task; assert return code `1` and printed status line equals
   the real status.
5. Gate + receipt.

**Files:** `src/grounded_kernel/evolution/supervisor.py`,
`src/grounded_kernel/cli.py`, `tests/test_evolve_verdict.py`.

## Phase H2 — Receipt and ledger provenance honesty (F4, F6, pipeline mock)

**Goal:** no fabricated numbers or hashes in receipts, ledgers, manifests.

Steps:
1. Fail-first: `tests/test_efficiency.py` — feed rows lacking
   prompt/completion columns; assert receipt fields are `None` and report
   prints `unavailable` (fails today: fabricated 80/20).
   `tests/test_evolution.py` — simulate git failure in
   `git_get_head_commit` (mock `subprocess.run` raising); assert `None`,
   and assert `results.tsv` row contains `unknown` (fails today: `0000000`).
2. Implement spec F4 (`efficiency.py:318-321` → `None` +
   `token_split_available` flag + report rendering) and F6
   (`supervisor.py:348-362` → `Optional[str]`; writers at `:894`, `:910`
   write `unknown`).
3. `pipeline.py:312-320` mock path: `manifest.git_head = None`;
   `qa.py:240` stage-check must treat mock mode as an explicit
   `skipped-mock` result, never as a pass via a placeholder string.
4. Regression: `format_efficiency_report` golden-output test with missing
   split; QA stage-check unit test for the mock path.
5. Gate + receipt.

**Files:** `src/grounded_kernel/efficiency.py`,
`src/grounded_kernel/evolution/supervisor.py`,
`src/grounded_kernel/pipeline.py`, `src/grounded_kernel/qa.py`,
`tests/test_efficiency.py`, `tests/test_evolution.py`, `tests/test_qa.py`.

## Phase H3 — atheneum DB compliance (F3)

**Goal:** GKH-private archive tables move to a GKH-owned DB; atheneum's DB
is never opened by GKH sqlite code again.

Steps:
1. Fail-first: `tests/test_context_graph.py` — construct the archive path
   default via a Kernel with `_cwd` set to a tmp dir; assert it equals
   `<tmp>/.gkh/archive.db` and that no `sqlite3.connect` targets any path
   under `~/.atheneum` (fails today: default is the atheneum DB).
2. Implement: `kernel.py:2522-2543` default becomes `.gkh/archive.db`
   (mkdir parents, create if missing); `dream.py:108-135` and
   `context_graph.py:138,360-434` consume the same resolver. Explicit
   `archive_db_path` override stays.
3. Regression: dream pass writes only into the GKH-owned file
   (assert atheneum path file mtime unchanged / file absent in tmp HOME).
4. Integration: `k.close_thread` + `k.recall_thread` round-trip against
   the new default location.
5. Gate + receipt. CHANGELOG note: legacy tables in atheneum.db are
   abandoned in place, by decision (spec F3).

**Files:** `src/grounded_kernel/kernel.py`,
`src/grounded_kernel/evolution/dream.py`,
`src/grounded_kernel/context_graph.py`,
`tests/test_context_graph.py`, `tests/test_dream.py`.

## Phase H4 — Silent-failure surfacing (F7, F8)

Steps:
1. Fail-first: `tests/test_queue.py` — write a corrupt `metadata.json`;
   assert status `"ERROR"` and exclusion from READY order (fails today:
   `"READY"`). `tests/test_rules.py` — mock `subprocess.run` to raise;
   assert payload carries `seed_errors` (fails today: silent).
2. Implement spec F7 (`queue.py:125-134` + `### Error Tracks` reporting)
   and F8 (`rules.py:299-325` → `seed_errors` on the payload).
3. Regression: DONE-track with corrupted JSON is never re-executed;
   rule-graph with failed seeding is distinguishable from empty KB.
4. Gate + receipt.

**Files:** `src/grounded_kernel/queue.py`, `src/grounded_kernel/rules.py`,
`tests/test_queue.py`, `tests/test_rules.py`.

## Phase H5 — Diff hygiene and elitism failure (F5)

Steps:
1. Fail-first: `tests/test_evolution.py` — tmp workspace containing a
   binary `.db` file; `_diff_workspace` output must not mention it
   (fails today). Second: force `git apply` failure of the elitism patch;
   assert campaign status `"ELITISM_RESTORE_FAILED"` (fails today: warn
   and continue).
2. Implement spec F5 (exclusion list + hard campaign stop on restore
   failure).
3. Gate + receipt.

**Files:** `src/grounded_kernel/evolution/supervisor.py`,
`tests/test_evolution.py`.

## Phase H6 — Receipts-layer compliance sweep (F9)

**Goal:** every external command goes through `receipts.run_command` /
`ctx.run`; provenance is complete. Split into per-file sub-phases, each
with its own fail-first test asserting the command appears in
`provenance.commands`:

- H6a `qa.py` (incl. removing `shell=True` on `manifest.verify_cmd` —
  argv list conversion) + `tests/test_qa.py`
- H6b `pipeline.py` (`shell=True` at `:120` first, then `:199-208,264,268,
  316,392`) + `tests/test_pipeline.py`
- H6c `audit.py` (`:137,152,166,180` — docstring claims receipt coverage;
  make it true) + `tests/test_audit.py`
- H6d `evolution/supervisor.py` (12 sites) + `tests/test_evolution.py`
- H6e `kernel.py:2377` spawn worker (timeout must leave a receipt) +
  `tests/test_spawn.py`
- H6f `cli.py:146-147`, `opencode_eval.py:89`,
  `swebench_runner.py` remaining sites, `swebench_batch_eval.py`
- H6g repo-wide verification: `rg -n "subprocess\.|os\.system|os\.popen" \
  src/grounded_kernel --type py` returns only `receipts.py` internals and
  explicitly justified exceptions listed in the receipt.

Each sub-phase: gate + receipt (numstat). `shell=True` eliminations state
the command-string behavior delta explicitly.

## Phase H7 — Dead code and vocabulary (F10, F11)

Steps:
1. Delete `swebench_runner.py:72,130` dead functions and root
   `run_test_prop.py`. Pre-check: `rg -n "run_gkh_swebench_task|
   run_opencode_swebench_task|run_test_prop" --type py .` → zero call
   sites (paste output in receipt).
2. AGENTS.md wording clarification per spec F11 (QA/audit verdicts vs
   gate decisions). Doc-only.
3. Final full gate + compileall + banned-pattern scan across the whole
   repo; final receipt summarizing all phases' numstat totals.

**Files:** `src/grounded_kernel/swebench_runner.py`, `run_test_prop.py`,
`AGENTS.md`.

---

## Phase order rationale

H0 first (red gate blocks all other verification). H1–H2 next (active
fabrication channels). H3–H5 structural honesty. H6 last (largest,
behavior-neutral sweep). H7 cleanup.

## Global completion criteria

- `.venv/bin/python -m unittest discover -s tests` → `OK`, 0 failures,
  0 errors.
- Banned-pattern scan clean repo-wide (justified detector data excepted).
- `python3 -m compileall -q src/ tests/` exit 0.
- All seven phase receipts present in `CHANGELOG.md` with real numstat
  output and fail-first evidence.
- Atheneum discovery `1007801` updated with the closing verdict.
