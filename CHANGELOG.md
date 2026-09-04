# Grounded Kernel Harness (GKH) Changelog

All notable changes to the Grounded Kernel Harness are documented in this file.

---

## [Unreleased]

- **Campaign honesty and self-evaluation enforcement** (2026-09-04, commit `45b9949ae3`):
  - Added the campaign honesty/self-evaluation spec (`docs/design/2026-09-04-gkh-campaign-honesty-and-self-evaluation-spec.md`) and runtime evaluation artifacts for driver/supervisor campaign endings: initial hypothesis, verified root cause, diagnosis match, correction, verification summary, receipts, and training export path.
  - Hardened evolution gates so mutated plugin candidates execute real plugin verbs and mutated skill candidates verify the candidate recipe content, not a pre-existing registered skill name.
  - Made ledger verification local-first for valid local journals, corrupt local journals fail loudly, and tightened the mechanical task ledger so generic grep/write/pytest receipts cannot satisfy target-specific inspect/patch/verify steps.
  - Fixed gate path scoping (`bench.py` no longer mangled by prefix stripping; same-basename different-directory patches are rejected) and added local `lefthook.yml` plus a CI campaign-honesty regression gate.
  - Closed SQLite connections in production archive/evolution/telemetry paths and fixed direct SQLite test fixtures that relied on `with sqlite3.connect(...)` without closing.

### Receipt — Campaign honesty and self-evaluation
Local gate: `uv run python -m unittest discover -s tests` -> `Ran 828 tests in 323.714s / OK (skipped=1)`; focused honesty gate: `uv run python -m unittest tests.test_evolution_gate_candidate_execution tests.test_ledger_local_first tests.test_mechanical_ledger_strict tests.test_gate_path_scope_strict tests.test_campaign_evaluation tests.test_sqlite_resource_hygiene tests.test_local_hooks_config -v` -> `Ran 17 tests / OK`; `uv run python scripts/banned_patterns_lint.py` -> `Scanned 90 production source files — 0 violations`; `git diff --check` -> clean. Remote CI: GitHub Actions `gate` run `33912856943` -> PASS in `5m1s`.

- **Live-battery hardening series (2026-09-02, commits `3be53a4440`, `e1291f2f55`, `0d7fb840a4`, `06b90293d3`)** — six-episode live battery against the strix llama.cpp endpoint, 6/6 episodes DONE with independent verification PASS:
  - **Reasoning off-switch** (`src/grounded_kernel/llm.py:47-59,238-239,286-287`): `GKH_LLM_REASONING_EFFORT=off|none` now also sends `chat_template_kwargs={"enable_thinking": false}` — the hard no-think knob for llama.cpp chat-template models. Live probe: `reasoning_effort` alone did not stop reasoning spirals; `enable_thinking=false` did (3 vs 6+ completion tokens on a trivial prompt).
  - **Truncation-loop breaker** (`src/grounded_kernel/driver.py:1244-1250,1283-1299,1956-1958`): consecutive `finish_reason=="length"` turns with no code execution are counted; strike 2 injects a forced minimal directive, strike 3 terminates with the new episode status `TRUNCATION_LOOP` (mapped in `src/grounded_kernel/evolution/supervisor.py:882`). Ends the 2048→8192 budget-refill spiral that previously burned to `DOSE_EXCEEDED`.
  - **DONE-recognition gap closed** (`src/grounded_kernel/driver.py:1925-1944`): a DONE claim riding a rejected code block now runs `verify_cmd` after the block is processed; green accepts DONE immediately instead of depending on the model re-claiming (the E5 stall shape).
  - **Receipt-grounded auto-close (F4)** (`src/grounded_kernel/driver.py:196-220,1885-1904`): when the model itself runs the episode's `verify_cmd` green via `k.exec` after a successful `k.patch`/`k.edit`/`k.write`, the episode closes DONE on the receipt — the prose DONE claim is optional ceremony. Do-nothing guard: no prior workspace modification, no close.
  - **W1/W2 orphan wiring** (`src/grounded_kernel/driver.py:784-866,1271-1276,1949-1951`, `src/grounded_kernel/plugins/context_manage.py`): the MechanicalTaskLedger 4-line status card is injected into turn observations (`driver.py:1503,1862`) and `check_done_validity()` gates DONE claims (`driver.py:1534,1590`); `context_manage` now answers from the live `Kernel._context_sessions` registry (`kernel.py:363`) of `PagerSessionView`s registered per episode under try/finally — the hardcoded demo map is deleted, and unsupported actions (pin/unpin/demote on pager-managed segments) are honest refusals.
  - **`/v1`-suffix `/props` probe fix** (`src/grounded_kernel/llm.py:74-102`): llama.cpp serves `/props` at the server root; the shared `probe_server_props` strips `/v1`|`/v1beta` first, suffixed path as fallback. Kills the silent 32768 fallback against `-c 131072` servers.
  - **Control-token degradation tripwire** (`src/grounded_kernel/driver.py:151-158,1427-1443`): literal `<|mask_start|>`/`<|mask_end|>`/`<|endoftext|>` in a response = degraded-server signal; strike 1–2 inject a harness note, strike 3 terminates `INFRA_ERROR` recommending a server restart. Count exposed as `control_token_strikes` in the episode result.
  - **Prompt-mass ratchet** (`src/grounded_kernel/driver.py:1026`, `tests/test_driver.py:698-710`): the episode system prompt is built by the pure `build_episode_system_prompt()`; a gate test pins it at 1115 est. tokens (measured 1014 + 10% headroom, target class Pi's ~1.3KB). The cap only ever goes down. Mandate/directive phrasing swept from prohibitions to affirmative redirects (7 sites).
  - **Typed endpoint connector + iGPU/NPU router** (`src/grounded_kernel/endpoint.py`): `Endpoint`/`health`/`props`/`context_window`/`chat`/`speed_probe`/`Router`. `health()` falls back to `{base_url}/models` because FastFlowLM has no `/health` (live-verified 2026-09-02). Live-verified against strix llama.cpp and the FastFlowLM NPU route (llama3.2:1b, 61 tok/s server-reported decode). NPU from `STRIX_NPU_BASE_URL` only — no hardcoded ports.
  - **Tiered pre-commit gate** (`.githooks/pre-commit`, `core.hooksPath=.githooks`): fast tier runs banned-pattern lint + wiring tier + empty-module block; tracks claiming COMPLETED run the full gate at commit time; the hook sanitizes `GIT_*` env before gates (the unsanitized incident let test-side git commands rewrite the branch mid-hook). `gkh-rust` hook additionally blocks `mod`-undeclared new modules.
  - **Gate history**: 622 → 645 → 674 → 687 → 705 tests OK (`skipped=1..2`; skips are env/live-gated by design).
  - **Operational finding (server decay)**: long-lived llama.cpp servers degrade with uptime and begin emitting literal control tokens (`<|mask_start|>`…) in place of usable output. Rule: fresh server per battery; no shared slots with operator smoke tests.
- **Track `gkh_distributed_remote_kernel_rpc` — Distributed Remote Kernel RPC & Worker Daemon**:
  - **Zero-Dependency Worker Daemon** (`src/grounded_kernel/daemon.py`): Built-in HTTP/JSON-RPC server running an in-process Kernel, with Bearer token authentication, path sandboxing, and dynamic verb dispatch via `gkh daemon --port 9090`.
  - **Transparent Remote Kernel Client Proxy** (`src/grounded_kernel/remote.py`): Reconstructs typed `Response` objects containing verified remote `CommandReceipt` records and duck-types local `Kernel` seamlessly via `connect(remote="http://...", auth_token="...")`.
  - **Ephemeral Worktree Sandboxing** (`src/grounded_kernel/worktree_manager.py`): Provisions and reliably tears down isolated git worktrees per session/generation with automated stale worktree scavenging.
  - **Hardware Lock & GPU Mutex Leasing** (`src/grounded_kernel/hardware_lock.py`): Implements non-blocking/timed Linux `flock` leasing (`/tmp/gkh-gpu.lock` / `gpu_lease()`) ensuring serialization on shared GPU hardware.
  - **Full Distributed Test Verification**: 7 new unit and integration tests (`tests/test_remote_rpc.py`, `tests/test_worktree_manager.py`, `tests/test_hardware_lock.py`, `tests/integration/test_distributed_daemon_e2e.py`) passing 100% green.
- **Track `gkh_distilled_evolutionary_engine` — Universal Autoresearch & Evolutionary Discovery**:
  - **Autoresearch Frozen Evaluation Contract** (`src/grounded_kernel/evolution/fitness.py`): Enforces immutable verification gates, per-candidate timeouts, and structured `results.tsv` append-only experiment logging.
  - **Darwinian Selection & Clean Rollback** (`src/grounded_kernel/evolution/supervisor.py`): Instant git worktree rollbacks (`git checkout -- <target>`) on failed/regressed candidates; multi-target stagnation rotation.
  - **Hyperloom Hardware & Critic Verification** (`src/grounded_kernel/evolution/mutator.py`): Injects RDNA3/3.5 Wave32 WMMA intrinsics, LDS alignment, and $\le 71$ VGPR bounds; detects CDNA/Wave64 misuse before compilation.
  - **OpenEvolve Lineage & Pareto Tracking** (`src/grounded_kernel/evolution/learning_log.py`): Multi-objective Pareto frontier tracking across latency/speedup, code deletion simplicity, and memory footprint.
- **Track `gkh_mechanical_ledger_and_forgiveness` — Mechanical Task Ledger & Forgiveness Layer**:
  - **Mechanical Task Ledger** (`src/grounded_kernel/context_graph.py`): Deterministic task step tracking (`inspect_target`, `apply_patch`, `verify_gate`) driven strictly by raw `CommandReceipt` facts; pinned 4-line status card on every turn; refusal of premature `DONE` claims until gate passes with exit code 0.
  - **The Forgiveness Layer** (`src/grounded_kernel/kernel.py`, `driver.py`): `k.edit` with sliding-window whitespace tolerance and fuzzy anchor suggestions; 1-line surgical error feedback (`format_surgical_error_hint`); automatic kwarg alias normalization (`normalize_verb_kwargs`).
  - **Host Hardware Resource Safety**: Cargo compilation bounded to `-j 4` and test execution bounded to `-- --test-threads=1` in `k.verify()`, preventing desktop VRAM/RAM starvation.
- **Adversarial Audit Verification**: Fully audited by independent adversarial agent (`d3f51863...`); all 621 test cases passing (0 failures) in 318s.

### Changed / Fixed
- **H7: Dead code removal and verdict-vocabulary clarification** (honesty remediation spec F10/F11):
  - Deleted `run_gkh_swebench_task` and `run_opencode_swebench_task` from `swebench_runner.py` (zero call sites repo-wide, verified by rg) and root-level `run_test_prop.py` (ad-hoc debug harness). Newly-unused imports removed with them — no suppressions.
  - `AGENTS.md`: verdict rule now names both domains explicitly — QA/audit verdicts are `PASS`/`FAIL`/`INCONCLUSIVE`; campaign statuses (`RESOLVED`/`UNRESOLVED`/`STOPPED_BY_SIGNAL`/`ITERATION_LIMIT`/`ELITISM_RESTORE_FAILED`) and gate decisions (`ACCEPTED`/`REJECTED`/`QUARANTINED`) are separate, documented domains.

### Receipt — Phase H7
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 525 tests in 219.509s / OK (skipped=16)`; `python3 -m compileall -q src/ tests/` → exit 0
Pre-check: `rg -n "run_gkh_swebench_task|run_opencode_swebench_task|run_test_prop" --type py .` → only their own definitions (zero call sites)
Banned-pattern scan: only hit is AGENTS.md:10 — the policy text itself
Files (`git diff --numstat b4acf0a4c6..`):
```
5	1	AGENTS.md
0	174	src/grounded_kernel/swebench_runner.py
-	run_test_prop.py deleted (untracked debug script)
```

## Remediation complete — all phases H0–H7 PASS

Audit: atheneum discovery `1007801`. Spec/plan: `docs/honesty_remediation_spec.md`, `docs/honesty_remediation_plan.md`. Phase hashes: H0 `0cfaec67ac`, H1 `738a4a85c`, H2 `d707bc77f2`, H3 `4e9349eba8`, H4 `cfe41ba98b`, H5 `9695233558`, H6 `b4acf0a4c6`, H7 (this entry's commit). Gate went from `FAILED (failures=2)` at base `3d75609953` to `Ran 525 tests / OK (skipped=16)`.

### Changed / Fixed
- **H6: Every external command goes through the receipts layer** (11 production files, honesty remediation spec F9 — subagent-executed, orchestrator-verified):
  - `receipts.py`: `run_command` gains `input_text` (stdin piping); `CommandReceipt` gains a `stdin` field so piped input (e.g. the elitism patch) is provenance too.
  - Converted all 38 raw `subprocess`/`os.system` sites: `qa.py` (incl. `shell=True` gate run → `["sh", "-c", cmd]` with the receipt recorded on the new `QAResult.command_receipts`), `pipeline.py` (incl. investigator `shell=True`), `audit.py` (`_git_changed_files` receipts now actually land in `provenance.commands` — the module docstring's claim is finally true), `evolution/supervisor.py` (12 sites incl. `git apply` via `input_text`), `kernel.py` spawn worker (timeout path now leaves a receipt — previously invisible), `cli.py`, `opencode_eval.py`, `swebench_runner.py`, `swebench_batch_eval.py`, `rules.py` seed commands.
  - Documented deviations: missing executable raises `KernelError` (was `FileNotFoundError`) at uncaught paths; previously unbounded commands carry explicit bounds (clone/batch runs 3600s); merged-stderr sites concatenate stdout+stderr.
  - New static guard `tests/test_receipts_compliance.py` (AST-based, alias-aware) — raw process spawning outside `receipts.py` now fails the gate. Allowlist: empty.

### Receipt — Phase H6
Gate (orchestrator re-run, not subagent claim): `.venv/bin/python -m unittest discover -s tests` → `Ran 525 tests in 230.263s / OK (skipped=16)` (517 baseline + 8 new, no new skips)
Fail-first: `tests/test_receipts.py` + `tests/test_receipts_compliance.py` + `test_qa_records_gate_command_receipt` before conversion → `FAILED (failures=1, errors=6)` — `TypeError: run_command() got an unexpected keyword argument 'input_text'`, `AttributeError: 'QAResult' object has no attribute 'command_receipts'`, compliance guard listed 38 offenders.
Banned-pattern scan: hits are pre-existing detector pattern tables only (`qa.py:60`, `audit.py:43-47`, `rules.py:57`).
Orchestrator rg sweep: only real `subprocess.run` left in production is `receipts.py:76` itself (remaining hits: docstring + `audit_security.py` regex pattern data).
Files (`git diff --numstat 9695233558..`; new files via `wc -l`):
```
22	21	src/grounded_kernel/audit.py
10	3	src/grounded_kernel/cli.py
23	46	src/grounded_kernel/evolution/supervisor.py
11	15	src/grounded_kernel/kernel.py
20	23	src/grounded_kernel/opencode_eval.py
41	34	src/grounded_kernel/pipeline.py
20	26	src/grounded_kernel/qa.py
16	2	src/grounded_kernel/receipts.py
10	5	src/grounded_kernel/rules.py
6	6	src/grounded_kernel/swebench_batch_eval.py
38	36	src/grounded_kernel/swebench_runner.py
6	5	tests/test_diff_hygiene.py
4	4	tests/test_pipeline.py
27	0	tests/test_qa.py
5	2	tests/test_silent_failures.py
+	tests/test_receipts.py, tests/test_receipts_compliance.py (new)
```

### Changed / Fixed
- **H5: Workspace diff hygiene and honest elitism failure** (`evolution/supervisor.py`, honesty remediation spec F5):
  - `git_diff_including_untracked` now excludes `*.db`, `*.db-shm`, `*.db-wal`, and `.gkh/` — binary database content in candidate patches previously made the elitism `git apply` fail (observed live: `cannot apply binary patch to 'atheneum.db'`).
  - Elitism restore failure (`git apply` of the best organism's patch after workspace reset) now terminates the campaign immediately with status `ELITISM_RESTORE_FAILED` and a `restore_error` field, instead of printing a warning and reporting results measured against a workspace that no longer matches them.

### Receipt — Phase H5
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 517 tests in 212.513s / OK (skipped=16)`
Fail-first: `tests/test_diff_hygiene.py` before the fix → `FAILED (failures=2)`: binary `.db`/`.gkh/` content present in workspace diff; `git apply` failure left status as a normal result with no `restore_error`.
Banned-pattern scan: clean (exit 1, no hits)
Files (`git diff --numstat cfe41ba98b..`; new file via `wc -l`):
```
28	3	src/grounded_kernel/evolution/supervisor.py
125	0	tests/test_diff_hygiene.py (new file, 125 lines)
```

### Changed / Fixed
- **H4: Silent failures surfaced in queue and rule seeding** (`queue.py`, `rules.py`, honesty remediation spec F7/F8):
  - `read_track_metadata`: corrupt `metadata.json` now yields `status="ERROR"` with `failure_reason` — never silently `READY` (which would re-execute finished/broken work). `TrackMetadata.from_dict` no longer coerces unknown status strings to READY either (now ERROR with reason).
  - `scan_tracks` never flips ERROR tracks to BLOCKED/READY; `run_work_order_queue` skips ERROR tracks (recorded in `phases_failed`, plan marked not-clean, no halt); `format_queue_board` shows an `ERROR` count.
  - `rules.seed_rule_graph` returns new `SeedResult` (a `list` subclass, backward-compatible for iteration) with a `seed_errors` side-channel: atheneum CLI failures in both seeding sources are recorded instead of swallowed by bare `except: pass`. Empty graph + seeding failure is now distinguishable from a genuinely empty knowledge base. (Discovered while testing: the atheneum CLI silently *creates* a missing DB and returns rc=0 — a failure there needs a missing binary, which the test simulates via patch.)

### Receipt — Phase H4
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 515 tests in 211.785s / OK (skipped=16)`
Fail-first: `tests/test_silent_failures.py` before the fix → `FAILED (failures=4, errors=1)`: corrupt metadata returned status `READY`; unknown status string coerced to `READY`; `AttributeError: seed_errors`.
Banned-pattern scan: hits in `rules.py` are the detector pattern tables themselves (lines 56, 159, 166-167, 400) — justified, not in the diff's logic.
Files (`git diff --numstat 4e9349eba8..`; new file via `wc -l`):
```
33	8	src/grounded_kernel/queue.py
27	7	src/grounded_kernel/rules.py
103	0	tests/test_silent_failures.py (new file, 103 lines)
```

### Changed / Fixed
- **H3: GKH-private thread archives moved out of atheneum's DB** (`kernel.py`, `context_graph.py`, `evolution/dream.py`, honesty remediation spec F3):
  - New `Kernel._archive_db()` resolver: default archive path is `<cwd>/.gkh/archive.db` (GKH-owned). Previously `close_thread`, `recall_thread`, `inspect_node`, the spawn-reject archival path, and the dream pass all defaulted to atheneum's memory DB — opening it with raw sqlite3 and creating GKH-private tables (`threads_archive`, `thread_nodes_archive`) inside a daemon-held database, violating the repo's CLI-only rule.
  - `context_graph._archive_thread_to_sqlite` now creates parent dirs (`.gkh/` is created on demand).
  - Dream pass default no longer falls back to atheneum; explicit `archive_db_path` override still honored everywhere.
  - Legacy archive rows previously written into atheneum.db are abandoned in place (spec decision: honest abandonment over silently rewriting the daemon's file).
  - Regression note: the first insertion of `_archive_db` split `__init__` mid-body (25 errors + 1 failure on the gate) — caught by the gate, repaired before commit.

### Receipt — Phase H3
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 509 tests in 220.886s / OK (skipped=16)`
Fail-first: `tests/test_archive_db_ownership.py` before the fix → `FAILED (failures=1, errors=1)`: `close_thread` payload `archived_to` was the atheneum DB path; dream pass opened the atheneum file.
Banned-pattern scan: hits are pre-existing feature strings only (`scaffold` verb docs, placeholder-interception detector at `kernel.py:677-683`, stubbed-functions prompt text at `:2142`) — none in the diff.
Files (`git diff --numstat d707bc77f2..`; new file via `wc -l`):
```
15	4	src/grounded_kernel/kernel.py
1	0	src/grounded_kernel/context_graph.py
3	6	src/grounded_kernel/evolution/dream.py
99	0	tests/test_archive_db_ownership.py (new file, 99 lines)
```

### Changed / Fixed
- **H2: Receipts, ledger, and manifests carry no fabricated provenance** (`efficiency.py`, `evolution/learning_log.py`, `evolution/supervisor.py`, `pipeline.py`, `qa.py`, honesty remediation spec F4/F6/F8):
  - `efficiency.py` (both batch and live receipt paths): the invented 80/20 prompt/completion split is deleted. Per-direction telemetry is either measured or unavailable — new `token_split_available` flag; `completion_share` / `prompt_mass_per_turn` are `None` when unmeasured; `format_efficiency_report` prints `unavailable`. Violated the file's own "Never estimate" rule.
  - `learning_log.append_results_tsv`: unknown commit is written as `unknown`, never the sentinel `0000000`; `commit` param is `Optional[str]`.
  - `supervisor.git_get_head_commit`: returns `None` on git failure (was sentinel `"0000000"` written into `results.tsv` keep/discard rows).
  - `pipeline.py`: `HandoffManifest.mock_run` flag added; mock mutator path sets it and leaves `git_head=None` (was `"mock_head_sha"`); real path failure leaves `None` (was `"untracked_worktree"`).
  - `qa.py`: `has_receipts` was vacuous (`bool(receipt_path)` — always true for a path QA itself writes); now checks the file exists. Mock runs get an explicit `SKIPPED (mock run — no mutation evidence required)` summary note instead of passing on vacuous evidence.
  - Three pre-existing QA tests encoded the vacuous pass; they now write a real `results.tsv` row (what a mutator actually produces) via `_write_results_tsv()`.

### Receipt — Phase H2
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 505 tests in 216.341s / OK (skipped=16)`
Fail-first: `tests/test_provenance_honesty.py` before the fix → `FAILED (failures=3, errors=4)`: `0000000` sentinel written for `commit=None`; `git_get_head_commit` returned `"0000000"` outside a repo; `AttributeError: token_split_available` / `mock_run` (fields absent); QA receipt showed `Summary Audit: VERIFIED` with a nonexistent receipt file.
Banned-pattern scan: hits are justified detector/fixture data only — `qa.py:59-60` (the banned-pattern regex table itself), `test_qa.py` fixtures deliberately containing TODO patterns, `pipeline.py:98,249,257` pre-existing `auto_scaffold`/placeholder-DB comments (unrelated, pre-existing), `pipeline.py:397` the word "placeholder" in the new honesty comment.
Files (`git diff --numstat 738a4a85c..`; new file via `wc -l`):
```
41	16	src/grounded_kernel/efficiency.py
5	2	src/grounded_kernel/evolution/learning_log.py
7	3	src/grounded_kernel/evolution/supervisor.py
6	3	src/grounded_kernel/pipeline.py
11	3	src/grounded_kernel/qa.py
11	0	tests/test_qa.py
148	0	tests/test_provenance_honesty.py (new file, 148 lines)
```

### Changed / Fixed
- **H1: `gkh evolve` verdict and exit code are real** (`src/grounded_kernel/evolution/supervisor.py`, `src/grounded_kernel/cli.py`, `tests/test_evolve_verdict.py`, honesty remediation spec F1):
  - `evolve_solution` and `evolve_solution_forever` return dicts now carry an explicit `status`: `RESOLVED` / `UNRESOLVED` (bounded) and `RESOLVED` / `STOPPED_BY_SIGNAL` / `ITERATION_LIMIT` (forever, via new `resolved_any` accumulator).
  - `cli.py` reads `res["status"]` with no default — a provider dict missing the key raises `KeyError` (loud kernel bug) instead of printing a fabricated `COMPLETED`. Exit code is 0 iff `RESOLVED`, else 1. Previously every campaign printed `COMPLETED` and exited 0 regardless of outcome.

### Receipt — Phase H1
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 498 tests in 213.828s / OK (skipped=16)`
Fail-first: `tests/test_evolve_verdict.py` before the fix → `FAILED (failures=2, errors=5)`: 5× `KeyError: 'status'` on the supervisor dicts; CLI did not raise on missing status key; CLI returned 1 for a RESOLVED campaign (`"RESOLVED" not in ("ACCEPTED", "COMPLETED")`).
Banned-pattern scan: `rg` on `supervisor.py`, `cli.py`, `test_evolve_verdict.py` → clean (exit 1, no hits)
Files (`git diff --numstat 0cfaec67ac..`, new file line count via `wc -l`):
```
2	2	src/grounded_kernel/cli.py
10	0	src/grounded_kernel/evolution/supervisor.py
171	0	tests/test_evolve_verdict.py (new file, 171 lines per `wc -l`)
```

### Changed / Fixed
- **H0: Test gate restored to green** (`tests/test_plugins.py`, honesty remediation spec F2):
  - Fixed `TestPluginLazyLoad.setUp` cross-test pollution: purging `grounded_kernel.plugins.*` from `sys.modules` left stale module objects bound as attributes on the parent package, so `from grounded_kernel.plugins import memoria` resolved to an orphaned module while `patch("grounded_kernel.plugins.memoria._bridge")` patched a fresh one (root cause of the `test_uncertified_math` discover-order failure). `setUp` now also deletes the stale parent-package attributes.
  - Added `skipUnless` guard (`needs_memoria_bridge`) on `test_flat_verb_dispatches_to_its_owning_plugin_without_namespacing`, which asserted a certified calc result against the hardcoded bridge binary `/home/feanor/Projects/memoria/target/release/phase35_bridge` without checking it exists (matches the existing `needs_magellan_db` pattern).
  - New regression test `test_purge_leaves_no_orphaned_modules` (fail-first evidence below).

### Receipt — Phase H0
Gate: `.venv/bin/python -m unittest discover -s tests` → `Ran 490 tests in 217.428s / OK (skipped=16)` (was: `Ran 489 / FAILED (failures=2, skipped=15)` at base `3d75609953`)
Fail-first: `test_purge_leaves_no_orphaned_modules` → `FAILED` before the setUp fix (`First extra element 0: 'memoria'` — stale parent-package attribute detected); pre-existing HEAD failures `test_flat_verb_dispatches_to_its_owning_plugin_without_namespacing` (`AssertionError: None is not true`) and `test_honest_negatives_abstain_not_violation` (`AssertionError: False is not true`) both pass after.
Banned-pattern scan: `rg -n 'TODO|FIXME|HACK|XXX|for now|placeholder|scaffold|NotImplementedError' tests/test_plugins.py` → clean (exit 1, no hits)
Files (`git diff --numstat 3d75609953..HEAD`):
```
39	0	tests/test_plugins.py
```

### Added
- **Circuit Breaker Terminal Diagnostic Reassessment** (`src/grounded_kernel/driver.py`, `src/grounded_kernel/evolution/supervisor.py`, `tests/test_driver.py`):
  - Strike 1: Short generic repetition warning ("You already executed this exact code block...").
  - Strike 2: Escalated notice displaying exact duplicated code preview, turn distance, and warning of impending hard abort.
  - Strike 3: Hard execution freeze (disabling further wasteful tool/code turns) with a forced terminal diagnostic prompt (`CIRCUIT BREAKER TERMINAL DIAGNOSTIC`) that prompts the model for:
    1. Root Cause: Why it repeated the exact code instead of advancing.
    2. Failed Hypothesis: What assumption or expectation proved false.
    3. Next Generation Action: What alternative strategy or tool should be pursued.
  - Supervisor Integration: Terminal diagnostic is captured into `worker_result["terminal_diagnostic"]` and persisted to `EpisodeOrganism.reflection` and `TrajectoryMiner` in `EvolutionaryLog`, directly feeding `ReflectiveMutator` for generation $N+1$.

### Added
- **Supervisor Multi-Generation Lineage Memory** (`src/grounded_kernel/evolution/supervisor.py:19-140, 303-322, 383-390, 414`, `tests/test_evolution.py:444-526`, commit `a85f36cde4`):
  - `SupervisorMetaAgent` extracts and accumulates discovered target file paths (from `k.read`, `k.patch`, `k.write`, and git diffs) and successful search/context queries (from `k.search`, `k.context`, `k.investigate`, `k.find`) across worker generations.
  - Subsequent generation prompts receive accumulated deduplicated target files (`### [PRIOR DISCOVERED TARGET FILES]`, capped at 10) and query results (`### [PRIOR SUCCESSFUL QUERIES & CONTEXT]`, capped at 10), preventing loss of discovery context across evolutionary generations.
- **SSE Streaming LLM Client with Partial Trajectory Survival** (`src/grounded_kernel/llm.py:72-168`, `tests/test_llm.py:194-219`, commit `b8604d1ae7`):
  - `complete()` now defaults to Server-Sent Events (`stream: true`, `stream_options: {"include_usage": true}`), incrementally parsing streaming chunks and assembling `content` alongside `reasoning_content` (wrapped in `<thought>` blocks).
  - Partial trajectory survival: if the stream disconnects before `[DONE]`, `complete()` returns the accumulated tokens with `usage["stream_interrupted"] = True` instead of raising an unhandled exception.
  - Added `GKH_LLM_STREAM=0` (or `false`/`no`/`off`) environment variable switch to fall back to unary non-streaming HTTP POST requests.
- **Driver & LLM Temperature Environment Wiring** (`src/grounded_kernel/driver.py:320-343`, `src/grounded_kernel/llm.py:194-202`, `tests/test_driver.py:112-136`, `tests/test_llm.py:181-192`, commit `b8604d1ae7`):
  - Wired `GKH_DRIVER_TEMPERATURE` and `GKH_LLM_TEMPERATURE` environment variables to configure agent loop and LLM completion temperatures (defaulting to `0.0` if unset). Explicit `temperature` arguments take precedence over environment variables.

### Changed / Fixed
- **Turn Budget Expansion for SWE-bench Batch Evaluation** (`src/grounded_kernel/swebench_batch_eval.py:226`, commit `a85f36cde4`):
  - Increased `turns_per_generation` from 4 to 12 in `run_single_gkh_task`, resolving task starvation on complex multi-turn investigations.
- **Bounded Exec Observations in ContextPager** (`src/grounded_kernel/driver.py:194-209`, `tests/test_driver_pager.py:96-165`, commit `a85f36cde4`):
  - `ContextPager` preserves bounded stdout/stderr execution output (up to 500 characters with 250+250 middle truncation `...` when oversized) as `Output: <snippet>` within compacted observation cards, retaining essential traceback/error signals across compaction while respecting the compaction budget.
- **ContextPager Preservation of `k.read` Content Across Compaction** (`src/grounded_kernel/driver.py:166-218`, `tests/test_driver_pager.py:65-94`, commit `b8604d1ae7`):
  - Fixed duplicate-turn loops caused by compaction stripping `k.read` file contents. `ContextPager` now retains read spans (up to 2,048 chars per read with `[Observation - Read {path}{span_str}]:` headers) in the compacted card. The card is bounded by `max(8192, max_prompt_tokens * 4)` characters with graceful elision to `[...content elided for budget...]` under memory pressure.

### Added
- **Memoria Neuro-Symbolic Plugin Expansion** (`src/grounded_kernel/plugins/memoria.py`, `tests/test_memoria_plugin.py`):
  - Added `k.solve(equation, var='x')` verb driving Memoria's pure Rust E-Graph linear solver.
  - Added `k.check_invariants(trace, language='rust')` verb driving Memoria's Rust ownership/borrow and C++ RAII Cortex validator.
  - Upgraded `k.calc(expression)` to evaluate multi-digit arithmetic, powers, and constant-folded symbolic expressions with Cortex certification.
  - Verified with 15 dedicated unit/integration tests in `tests/test_memoria_plugin.py`.

### Fixed
- **Elitism Workspace Restoration on Evolutionary Completion** (`src/grounded_kernel/evolution/supervisor.py`):
  - Resolved defect where `supervisor.run_episode()` tracked `best_organism`, but subsequent mutating generations left the workspace on disk in a failed state, causing external SWE-bench evaluators to measure broken files instead of the best patch.
  - Added automatic workspace cleanup (`git checkout . && git clean -fd`) and application of `best_organism.patch_diff` before episode exit.
- **ReflectiveMutator Thought-Tag Stripping & Robust JSON Parsing** (`src/grounded_kernel/evolution/mutator.py`):
  - Resolved issue where reasoning models outputting `<thought>` blocks caused JSON decoding failures.
  - Strips thought blocks and extracts markdown code blocks before JSON decoding, enabling live diversification based on 1,000-character test failure logs.
- **Execution-Only Placeholder Argument Interception** (`src/grounded_kernel/kernel.py`):
  - Intercepts literal `'path'`, `'target'`, and `'replacement'` strings strictly during `Kernel.patch()` runtime execution with an actionable `[HARNESS INTERVENTION]` prompt, while keeping free-form natural language and GCoT reasoning 100% unrestricted.

### Verified
- **259 passed, 3 subtests passed** (`pytest tests/`, exit code 0, 477.77s) — full test suite green across all modules.


### Fixed
- **GCOT rule feedback never settling from live runs** (`kernel.py`): `settle_interventions` accepted only lowercase `pass`/`fail`/`rejected` while the driver passes uppercase `PASS`/`FAIL`; the invalid-verdict branch fired and the driver's try/except swallowed it, so intervention-utility learning was dead on every live run. Case now normalized at the entry. Found by code audit 2026-08-22; fail-first test uses the driver's exact uppercase call shape.
- **RepeatToolReminder blind to multi-call blocks** (`driver.py`): repetition fingerprinting keyed only on the first k-call per code block, so any block with multiple calls evaded the detector. All calls are now fingerprinted; thresholds unchanged (notice at 2, hard intervention at 3). Motivated by memoria phase34 probes: small models re-emit identical tool calls 184–439×.
- **DONE-before-execute: completion without work** (`driver.py`): a message containing both a ```python block and a DONE claim took the terminal path without executing the block. The block now executes, its result is injected, and the DONE claim is rejected for that turn — DONE only counts after the model has seen its work's output. Found by the phase35 live smoke.

### Added
- **Memoria plugin** (`plugins/memoria.py`): `calc` / `memorize` / `recollect` verbs driving the memoria certified engine through the phase35 bridge binary (JSON CLI). Certified answers carry `certified: true`; abstains and bridge failures are honest structured payloads, never raised into the driver. All calls via the receipts layer; env `GKH_MEMORIA_BRIDGE` / `GKH_MEMORIA_STORE`.
- **Phase XXXV battery runner** (`scripts/run_phase35_battery.py` + `tests/test_phase35_battery.py`): 20-task measured battery (seed-42 artifact in memoria repo) driving a small local brain through `run_agent_loop` with the bridge verbs.

### Measured (phase35 battery, gemma-4-E2B @ 2B)
- Verdict FAIL: B1 4/20 correct+honest (bar 70%), B2 interventions fired (28 across 7 tasks; both induced loops caught) but no task recovered; **B3 clean: zero wrong certified answers, zero false recalls, cortex rejected all garbage admissions; B4 clean: leak-check + engine envelope parity**.
- New recorded failure taxonomy for the deferral curriculum: re-emission loops, abstain-ignoring, certified-answer override, DONE-trap alternation (correct answer on turn 0, then termination loops), Response-object stringification into memorize (cortex-rejected).
- Scaffold gap: intervention text is code-review-shaped ("apply your fix with k.patch()") and does not tell a calc-looping model how to terminate — interventions must become task-shaped. Fork under consideration: harness termination-protocol fix vs "caveman-talk" protocol (terse output discipline to starve chatter loops).

### Verified
- **230 passed** after the plugin (219 after the three fixes; 236 with battery tests) — `python -m unittest discover -s tests`, venv interpreter.

### Fixed
- **`k.context()` hang on slow/COW filesystems** (`kernel.py`): removed the `grounded_graph`/`grounded_index` path entirely. It built a fresh per-workspace SQLite index (`.grounded_index.db`) on every call; on btrfs with copy-on-write over a spinning disk, a cold index build hung 20+ minutes in uninterruptible disk sleep (`D` state) with no exception raised, so the `investigate()` fallback never triggered. `context()` is now a thin alias for `investigate()`, the same magellan-backed path that ran reliably all session.
- **`SupervisorMetaAgent` unbounded `git diff`** (`evolution/supervisor.py`): added `timeout=15` to the per-generation `git diff` subprocess call; previously unbounded and the confirmed cause of an evolutionary run appearing permanently stuck.
- **Silent zero-token accounting** (`evolution/supervisor.py`): `worker_result.get("tokens", 0)` always read 0 — the real key is nested under `worker_result["usage"]["total_tokens"]`. Fixed both call sites; token totals now match live llama-server telemetry.
- **`k.learn_skill()` never actually registering a skill** (`evolution/supervisor.py`): the resolved-task recipe was passed as `list[str]`, but `learn_skill()` requires `list[dict]` with a `"verb"` key. Every prior "resolved" run silently failed to synthesize a reusable skill. Fixed to pass proper `{"verb": ..., "note": ...}` steps.
- **`generations_run` reporting 0 when `max_generations=0`** (`evolution/supervisor.py`): `gen` was referenced after the loop without being initialized for the zero-iteration case; now initialized to `-1` before the loop so `gen + 1` reports correctly.
- **Path hallucination burning full turn budgets** (`evolution/supervisor.py`, `_build_generation_prompt`): the model repeatedly tried `cd /home/user` (a nonexistent path echoed from SWE-bench problem-statement boilerplate) and spent its last generation confirming `pwd` instead of patching. Fixed by injecting the real workspace root (`k._cwd`) into the generation prompt with an explicit instruction not to `cd`.
- **Invisible driver turns** (`driver.py`): turns where the model produced no valid code block, or repeated a prior exact code block, were silently `continue`d with no log line — several runs had unexplained gaps in the turn log. Both paths now print before continuing.
- **Harness-rule echo loop** (`driver.py`): once the missing-turn logging above surfaced it, found the model was echoing injected `[HARNESS RULE ...]` correction text back verbatim instead of acting on it. The "no code block" branch now detects this case and injects an explicit anti-echo correction instead of the generic retry message.
- **Off-topic rule matches** (`rules.py`): `match_rules()` was returning matches across all rule classes instead of scoping to actionable coding-invariant classes, producing 336 irrelevant "uncategorized" entries out of 436 nodes in `rule_graph_seed.json`. Added `CODING_INVARIANT_CLASSES` filter; a real test query now returns 13 correctly-scoped matches instead of 436.

### Verified
- **217 passed, 3 subtests passed** (`pytest tests/`, exit code 0, 673s) — full suite green after all fixes above.

## [0.4.7] - 2026-08-20

### Added
- **Continuous Memory Dream Consolidation (`k.dream`)** (`src/grounded_kernel/evolution/dream.py`, `kernel.py`):
  - `MemoryDreamer.consolidate_threads`: Scans closed threads in SQLite archive (`threads_archive`), merges overlapping session summaries, and distills verified invariant rules.
  - `MemoryDreamer.prune_rotted_rules`: Discards low-utility rules (< 0.20) from `data/rule_graph_seed.json`.
  - `k.dream(min_utility=0.20, dry_run=False)`: Coordinates complete memory consolidation pass, rewrites clean rules/threads, and runs SQLite `VACUUM` to reclaim disk storage.
  - Locally saved design spec: `docs/design/2026-08-20-continuous-memory-dream-consolidation.md`.
- **Test Suite Expansion**:
  - **215 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.6] - 2026-08-20

### Added
- **Multi-Tool Composite Plugin Synthesis** (`src/grounded_kernel/evolution/mutator.py`, `kernel.py`, `plugins/__init__.py`):
  - `ReflectiveMutator.synthesize_composite_plugin(plugin_name, workflow_description)`: Programmatically synthesizes AST-valid Python plugins that orchestrate multiple kernel verbs in a single in-memory execution graph.
  - `k.compose_plugin(name, workflow_spec, code=None)`: Evaluates candidate composite code against `EvolutionGate`, registers to `k.plugins.{name}`, persists to disk, and saves in Atheneum memory.
  - Locally saved design spec: `docs/design/2026-08-20-multi-tool-composite-plugins.md`.
- **Test Suite Expansion**:
  - **212 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.5] - 2026-08-20

### Added
- **Live Rule-Guided GCOT Driver Steerage & Outcome Settlement** (`src/grounded_kernel/driver.py`):
  - `run_agent_loop(guided=True)`: Recalls high-utility rules (`k.recall_rules`) and injects them as active reinforced invariants into the system prompt and `ContextGraph`.
  - In-flight GCOT Interception: Routes turn completions through `llm.guided_complete` to detect and steer banned reasoning patterns before execution.
  - Autonomous Outcome Settlement: Calls `k.settle_interventions` and rewards/penalizes active rules via `k.rule_outcome` on `PASS`/`FAIL` audit results.
  - Locally saved design spec: `docs/design/2026-08-20-live-rule-guided-gcot-driver.md`.
- **Test Suite Expansion**:
  - **209 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.4] - 2026-08-20

### Added
- **Multi-Agent Shared ContextGraph DAG & Atomic Sub-Thread Merging** (`src/grounded_kernel/context_graph.py`, `spawn_worker.py`, `kernel.py`):
  - `ContextGraph.export_subthread(thread_id)`: Serializes sub-thread DAG nodes and edges into exportable payload.
  - `ContextGraph.merge_subthread(subthread_data, parent_thread_id)`: Atomically merges child sub-thread into parent ContextGraph and links cross-thread `subtask_of` edge.
  - `ContextGraph.archive_rejected_subthread(subthread_data, reason)`: Isolates failed/rejected sub-threads directly into SQLite archive, preventing contamination of parent active working set.
  - `k.spawn` Integration: Child worker process records receipts into scoped sub-thread, exports in manifest, and parent automatically merges on verification acceptance (`k.rerun`).
- **Test Suite Expansion**:
  - **208 passed unit/integration tests** (`pytest tests/`, exit code 0).

---

## [0.4.3] - 2026-08-20

### Added
- **Live Plugin Synthesis & Atheneum Memory Persistence** (`src/grounded_kernel/plugins/__init__.py`, `kernel.py`):
  - `k.register_plugin_code(name, code, purpose=None, budget=400)`: Compiles Python code with `ast.parse`, verifies manifest contract, saves to disk (`~/.grounded_kernel/plugins/{name}.py`), writes to Atheneum memory (`gkh_plugin_{name}`), and registers handle live.
  - `k.load_persisted_plugins(budget=400)`: Scans disk and Atheneum memory to mount all saved plugins across sessions.
  - Auto-Persistence on `k.evolve_plugin`: Automatically persists `ACCEPTED` plugin mutations to disk and Atheneum.
- **A/B Benchmark-Driven Autonomous Evolution (`ab_eval.py evolve`)**:
  - `python -m grounded_kernel.ab_eval evolve --input eval_results.jsonl --limit 3`: Automated loop mining eval failure traces with `TrajectoryMiner`, synthesizing mutations with `ReflectiveMutator`, and evaluating against held-out benchmark tasks via `EvolutionGate`.
- **Test Suite Expansion**:
  - **205 passed unit/integration tests** (`pytest tests/`) + **2 live LLM self-evolution tests** (`tests/test_live_evolution_llm.py`).

---

## [0.4.2] - 2026-08-20

### Added
- **Autonomous Self-Evolution Engine** (`src/grounded_kernel/evolution/`):
  - `TrajectoryMiner` (`miner.py`): Extracts execution traces, command receipts, and failure points from ContextGraph threads and session histories.
  - `StateInvariantPredictor` (`invariants.py`): Evaluates abstract state transitions and receipt contracts to flag semantic divergence.
  - `ReflectiveMutator` (`mutator.py`): Performs trace-grounded reflective code/recipe mutations.
  - `MultiObjectiveFitness` (`fitness.py`): Evaluates accuracy, token efficiency, and enforces the zero-tolerance anti-cheat floor.
  - `EvolutionGate` (`gate.py`): Regression-locked gating for evolved skills and plugins.
- **New Self-Evolution Kernel Verbs**:
  - `k.evolve_skill()` and `k.evolve_plugin()`.
- **Self-Evolution Test Suite** (`tests/test_evolution.py`):
  - 12 comprehensive unit and integration tests passing sequentially.

---

## [0.4.1] - 2026-08-20

### Added
- **Multi-Turn Context Paging (`ContextPager`)** (`src/grounded_kernel/driver.py`):
  - In-flight microcompaction stripping `<thought>` blocks on turns > 1 turn old.
  - Dynamic tool observation truncation protecting prompt token budget headroom.
- **A/B Benchmark Evaluation Runner** (`src/grounded_kernel/ab_eval.py`):
  - Head-to-head empirical evaluation harness comparing raw LLM completion against Grounded Kernel agent loop.
  - Automated report generator computing success rate, wrong claim rate, abstention, and token efficiency.
- **Live Local LLM Verification (`Qwen3.6-35B` on `llama-server`)**:
  - Live execution receipts and empirical evaluation against local `llama.cpp` endpoint (`http://127.0.0.1:8080/v1`).
- **Robust Code Extraction & Abstention Steering**:
  - AST-validated bare text extraction in `_extract_code_block` preventing syntax errors on natural language thoughts.
  - Enhanced system prompt and repetition feedback steering negative probes to honest `UNKNOWN` exits.

---

## [0.4.0] - 2026-08-20

### Added
- **Topological ContextGraph & Thread Archival** (`src/grounded_kernel/context_graph.py`):
  - In-memory DAG representing ideas, decisions, symbols, and receipts with typed edges (`depends_on`, `modifies`, `verifies`, `refutes`, `subtask_of`).
  - 4-Tier token budget compiler (`compile_context(max_tokens)`):
    - Tier 0: Root Invariants
    - Tier 1: Active Thread Mind-Map + Collapsed 1-Line Thread Summary Cards
    - Tier 2: Paged Working Set (Nodes & Receipts) with automatic L0 microcompaction
    - Tier 3: Output Headroom
  - Lossless SQLite thread persistence (`threads_archive`, `thread_nodes_archive`) and demand-paging (`recall_thread`).
- **New Kernel Verbs**:
  - `k.open_thread()`, `k.close_thread()`, `k.recall_thread()`, `k.compile_context()`.
- **Live Local LLM Integration Tests** (`tests/test_live_context_graph_llm.py`):
  - 7-step live lifecycle verification against local `Qwen3.6-35B` on `llama-server`.
- **Authoritative System Documentation**:
  - `ARCHITECTURE.md`, `API.md`, `INVARIANTS.md`, and updated `README.md`.

---

## [0.3.0] - 2026-08-18

### Added
- **Guided Chain-of-Thought (GCOT) Interception** (`src/grounded_kernel/rules.py`):
  - Real-time reasoning interceptor matching banned thought patterns (`defer-work`, `stub-risk`, `skip-tests`).
  - Real-time steering prompts to maintain alignment before output generation.
  - Utility accrual and outcome feedback via `k.settle_interventions()`.
- **Reasoning Token Headroom & Parameter Normalization** (`src/grounded_kernel/llm.py`):
  - Enforced `max_tokens` / `max_completion_tokens` parameter compatibility for reasoning models.

---

## [0.2.0] - 2026-08-15

### Added
- **Dual Auditor Pair & Security Audit Floor** (`src/grounded_kernel/audit.py`, `audit_security.py`):
  - AST/regex banned-pattern detection scanning git diffs.
  - Hermetic test runner re-execution in isolated subprocesses.
  - Secret scanning (masked), dangerous syscall checks, and manifest delta verification.
- **Learned Skills & Subagent Spawn**:
  - `k.learn_skill()`, `k.run_skill()`, and `k.spawn()` with mandatory parent `k.rerun()` verification.

---

## [0.1.0] - 2026-08-10

### Added
- Initial Grounded Kernel narrow waist (`k.investigate`, `k.search`, `k.impact`, `k.review_changes`, `k.verify`, `k.recall`, `k.rerun`).
- Provenance enforcement and `CommandReceipt` capture.
- Magellan and Atheneum CLI connectors.
