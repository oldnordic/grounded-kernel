# GKH Campaign Honesty And Self-Evaluation Spec

Baseline inspected commit: `5de4eadc949eb54ef8ca51601b4b8988d17925d8`

## Goal

GKH must end every campaign, guided goal, and evolution run with a durable self-evaluation record: what the harness believed the problem was, what evidence supported that belief, whether the belief survived verification, what the actual root cause was when it did not, and which guardrails prevented or allowed false progress.

The same work also closes the false-green gaps found in the 2026-09-04 subsystem audit: evolution candidates must be evaluated by executing the proposed artifact, ledgers must verify local journals without Atheneum, campaign task ledgers must require exact gate evidence, path checks must use exact paths, and the local Git hooks must run the same enforcement as CI.

## Non-Negotiable Contract

- No candidate is accepted because it contains marker strings. Candidate code or recipe must execute against the declared eval task.
- No skill candidate is accepted by verifying the old registered skill. The proposed mutated recipe is the artifact under test.
- No plugin candidate is accepted until it is loaded in an isolated temp module path and at least one declared verb is executed through the real plugin interface.
- No local ledger journal corruption is hidden by falling back to Atheneum. Local corruption is a ledger verification failure.
- No campaign may report `RESOLVED` without a campaign evaluation record.
- No `DONE` claim may be accepted because a generic test command passed. The receipt must match the episode gate command when one is declared.
- No path scope check may rely on basename equality.
- No tests for these paths may replace the production subsystem with mocks. Allowed test doubles are real temp repos, real temp SQLite databases, local fixture files, and local subprocesses.
- No new placeholder text, deferred-work comments, fake receipts, canned success payloads, or scaffold-only code.

## Product Behavior

At the end of each run, GKH writes a campaign evaluation artifact under `.gkh/campaigns/<campaign_id>/evaluation.json` and includes a bounded summary in the returned response payload.

The evaluation record contains:

- `campaign_id`
- `task_statement`
- `terminal_status`
- `started_at`
- `finished_at`
- `hypotheses`: ordered records with `statement`, `source`, `evidence_receipt_ids`, `status`
- `initial_diagnosis`
- `final_root_cause`
- `diagnosis_correct`: boolean or `null` when unresolved
- `correction`: why the initial diagnosis was wrong, when it was wrong
- `verification`: gate command, receipt ids, return code, stdout/stderr digest
- `guardrails`: which enforcement gates ran, passed, failed, skipped, or were unavailable
- `training_export`: path and sha256 of the campaign corpus row emitted for this run

`diagnosis_correct` is `true` only when the final verified root cause is materially the same as the initial diagnosis. It is `false` when the campaign disproves its earlier theory or lands on a different root cause. It is `null` for unresolved, infrastructure-error, or stopped campaigns.

## Technical Design

### New Module: `src/grounded_kernel/evaluation.py`

Owns campaign-end evaluation records. It exposes:

```python
@dataclass(frozen=True)
class CampaignHypothesis:
    statement: str
    source: str
    evidence_receipt_ids: list[str]
    status: Literal["open", "confirmed", "disconfirmed", "superseded"]

@dataclass(frozen=True)
class CampaignEvaluation:
    campaign_id: str
    task_statement: str
    terminal_status: str
    started_at: str
    finished_at: str
    hypotheses: list[CampaignHypothesis]
    initial_diagnosis: str | None
    final_root_cause: str | None
    diagnosis_correct: bool | None
    correction: str | None
    verification: dict[str, Any]
    guardrails: dict[str, Any]
    training_export: dict[str, Any] | None
```

It provides:

- `build_campaign_evaluation(...) -> CampaignEvaluation`
- `write_campaign_evaluation(root: Path, evaluation: CampaignEvaluation) -> Path`
- `load_campaign_evaluation(path: Path) -> CampaignEvaluation`

The builder compares the earliest concrete hypothesis with the final verified root cause using deterministic normalization first: lowercase, strip punctuation, collapse whitespace, compare exact normalized strings and shared key technical nouns. If deterministic comparison cannot decide, set `diagnosis_correct` to `null` and record the uncertainty in `correction`.

### Modify: `src/grounded_kernel/evolution/gate.py`

Replace marker-only plugin validation with real candidate execution:

- Parse candidate plugin code with `ast.parse`.
- Load it from a temp file under a temp directory.
- Require `manifest()` to return a dict with non-empty `name`.
- Require `VERBS` to be a non-empty dict.
- Execute every eval task that declares `verb` and `args`.
- If eval tasks do not declare a verb, execute the first exported verb with an empty argument dict and require an honest response or non-`None` result.
- Reject exceptions as `tests_passed=False` with the exception message in `reasons`.

Replace skill validation:

- Parse mutated recipe JSON.
- Require a non-empty list of steps or a dict containing `steps`.
- Validate every step verb against the real kernel verb registry.
- Execute the proposed recipe in a temp kernel workspace or through a dedicated `verify_recipe_candidate` helper that takes recipe content directly.
- Never call `verify_skill(candidate.target_name)` as a proxy for the mutated artifact.

### Modify: `src/grounded_kernel/ledger.py`

Local journal verification is primary:

- `ledger_verify` must call `_fetch_chain` before checking Atheneum availability.
- If `.gkh/ledger/<session>.jsonl` exists and is valid, verify it even when Atheneum is missing.
- If local JSON parsing fails, return `available=true`, `verdict=FAIL`, with reason `local journal is corrupt`.
- If local journal is missing and Atheneum is missing, return the current unavailable payload.

### Modify: `src/grounded_kernel/context_graph.py`

Make `MechanicalTaskLedger` gate-exact:

- Inspection must cite at least one target file path when `target_files` is non-empty.
- Patch/application must cite a write/patch receipt touching at least one target file.
- Verification must require exact `verify_cmd` match when `verify_cmd` is set. Generic `pytest` or `cargo test` fallback is allowed only when no explicit command was supplied.

### Modify: `src/grounded_kernel/evolution/supervisor.py`

Fix path handling:

- Replace `raw.lstrip("ab/")` with exact `removeprefix("a/").removeprefix("b/")`.
- Reject scope changes unless the normalized path exactly equals the declared target path.
- Preserve the current artifact exclusions, but report `git_diff_including_untracked` failures as an explicit infrastructure error instead of returning an empty diff.

Add campaign-end evaluation:

- Every return path from `evolve_solution` and `evolve_solution_forever` must build and write `CampaignEvaluation`.
- The record must include gate outcomes: frozen gate check, reviewer gate, divergence gate, Darwinian decision, restore result, training export result.
- When a failed generation later succeeds with a different root cause, record the earlier hypothesis as `disconfirmed`.

### Modify: `src/grounded_kernel/driver.py`

For guided goals:

- Replace the current `auto_evolve` print-only block with evaluation persistence.
- When `auto_evolve=True`, store the mined trajectory summary in the campaign evaluation, even when no mutation is launched.
- Return the evaluation path and compact summary in the result dict.
- Do not swallow `recall_rules`, `recall`, ledger, or evaluation write failures silently. Surface them as guardrail statuses in the evaluation record.

### Modify: SQLite Call Sites

Close every SQLite connection deterministically in touched paths:

- `src/grounded_kernel/evolution/export.py`
- `src/grounded_kernel/evolution/dream.py`
- `src/grounded_kernel/plugins/atheneum.py` remains CLI-only; add a regression test proving `thread`, `tasks`, `task_done`, and `digest` do not open SQLite directly.

The full targeted SQLite hygiene test run must pass with `PYTHONWARNINGS=error::ResourceWarning`.

### Add Local Hook Enforcement

Add a versioned hook runner, `lefthook.yml`, matching CI:

- `uv run python scripts/banned_patterns_lint.py`
- `uv run python -m unittest discover -s tests`
- `scripts/verify-wiring.sh` when Rust files are staged

The hook must not depend on untracked local files. CI remains the source of truth, but local hooks prevent cheap regressions before push.

## TDD Plan

### Task 1: Evolution Gate Must Execute Plugin Candidates

Files:

- Modify: `src/grounded_kernel/evolution/gate.py`
- Test: `tests/test_evolution_gate_candidate_execution.py`

Red test command:

```bash
uv run python -m unittest tests.test_evolution_gate_candidate_execution.TestEvolutionGateCandidateExecution.test_broken_plugin_verb_is_rejected -v
```

Expected red result before implementation: verdict is currently `ACCEPTED`.

Test behavior:

```python
def test_broken_plugin_verb_is_rejected(self):
    candidate = MutationCandidate(
        target_name="broken_plugin",
        target_type="plugin",
        original_content="",
        mutated_content="def manifest():\n    return {'name': 'broken'}\n\nVERBS = {'explode': lambda ctx: 1 / 0}\n",
        reflection_notes="broken verb must not pass",
        ast_valid=True,
        metadata={},
    )
    verdict = EvolutionGate.evaluate_candidate(
        self.kernel,
        candidate,
        baseline_fitness=0.4,
        eval_tasks=[{"verb": "explode", "args": {}}],
    )
    self.assertEqual(verdict.verdict, "REJECTED")
    self.assertTrue(any("division by zero" in r for r in verdict.reasons))
```

Green implementation: load the candidate module from a temp file, call `manifest`, resolve `VERBS`, execute declared eval verbs, reject exceptions.

### Task 2: Evolution Gate Must Verify Mutated Skill Recipes

Files:

- Modify: `src/grounded_kernel/evolution/gate.py`
- Modify: `src/grounded_kernel/kernel.py`
- Test: `tests/test_evolution_gate_candidate_execution.py`

Red test command:

```bash
uv run python -m unittest tests.test_evolution_gate_candidate_execution.TestEvolutionGateCandidateExecution.test_unknown_mutated_skill_verb_is_rejected -v
```

Expected red result before implementation: candidate is currently accepted if the old registered skill verifies.

Test behavior:

```python
def test_unknown_mutated_skill_verb_is_rejected(self):
    candidate = MutationCandidate(
        target_name="existing_skill",
        target_type="skill",
        original_content='[{"verb": "read", "args": {"path": "x.py"}}]',
        mutated_content='[{"verb": "not_a_real_kernel_verb", "args": {}}]',
        reflection_notes="candidate recipe must be validated directly",
        ast_valid=True,
        metadata={},
    )
    verdict = EvolutionGate.evaluate_candidate(
        self.kernel,
        candidate,
        baseline_fitness=0.4,
        eval_tasks=[{"task": "validate recipe"}],
    )
    self.assertEqual(verdict.verdict, "REJECTED")
    self.assertTrue(any("not_a_real_kernel_verb" in r for r in verdict.reasons))
```

Green implementation: add `Kernel.verify_recipe_candidate(recipe, eval_tasks=None, budget=400)` and call it from `EvolutionGate.evaluate_candidate`; validate `candidate.mutated_content` directly against `kernel.verbs`; run candidate recipe through real kernel verbs when eval tasks require execution.

### Task 3: Ledger Must Verify Local Journals Without Atheneum

Files:

- Modify: `src/grounded_kernel/ledger.py`
- Test: `tests/test_ledger_local_first.py`

Red test command:

```bash
uv run python -m unittest tests.test_ledger_local_first.TestLedgerLocalFirst.test_valid_local_journal_verifies_without_atheneum -v
```

Expected red result before implementation: payload has `available=false`.

Test behavior:

```python
def test_valid_local_journal_verifies_without_atheneum(self):
    entry = make_valid_entry(session_id="s1", sequence=0, prev_hash="0" * 64)
    write_journal(self.root, "s1", [entry])
    self.kernel._atheneum_db = self.root / "missing.db"
    response = ledger_verify(self.kernel, "s1")
    self.assertEqual(response.payload["verdict"], "PASS")
```

Green implementation: read and verify local journal before Atheneum availability checks.

### Task 4: Ledger Corruption Must Fail Loudly

Files:

- Modify: `src/grounded_kernel/ledger.py`
- Test: `tests/test_ledger_local_first.py`

Red test command:

```bash
uv run python -m unittest tests.test_ledger_local_first.TestLedgerLocalFirst.test_corrupt_local_journal_fails_loudly -v
```

Expected red result before implementation: corruption is swallowed and verify returns unavailable or inconclusive.

Test behavior:

```python
def test_corrupt_local_journal_fails_loudly(self):
    journal = self.root / ".gkh" / "ledger"
    journal.mkdir(parents=True)
    (journal / "s1.jsonl").write_text("{not json}\n", encoding="utf-8")
    response = ledger_verify(self.kernel, "s1")
    self.assertEqual(response.payload["verdict"], "FAIL")
    self.assertIn("local journal is corrupt", response.payload["reason"])
```

Green implementation: return an explicit corruption sentinel from `_fetch_chain` and map it to `FAIL`.

### Task 5: Mechanical Ledger Requires Exact Evidence

Files:

- Modify: `src/grounded_kernel/context_graph.py`
- Test: `tests/test_mechanical_ledger_strict.py`

Red test command:

```bash
uv run python -m unittest tests.test_mechanical_ledger_strict -v
```

Expected red result before implementation: unrelated `grep`, unrelated `k.write`, and generic `pytest` can advance the ledger.

Required tests:

- `grep other.py` does not complete inspection for target `src/foo.py`.
- `k.write("other.py")` does not complete patch for target `src/foo.py`.
- `pytest` does not complete verification when `verify_cmd="pytest tests/test_foo.py"`.
- Exact command `pytest tests/test_foo.py` completes verification when return code is zero.

Green implementation: parse receipt argv into command text plus path evidence; require target matches and exact verify command.

### Task 6: Path Scope And Gate Path Checks Are Exact

Files:

- Modify: `src/grounded_kernel/evolution/gate.py`
- Modify: `src/grounded_kernel/evolution/supervisor.py`
- Test: `tests/test_gate_path_scope_strict.py`

Red test command:

```bash
uv run python -m unittest tests.test_gate_path_scope_strict -v
```

Expected red result before implementation: same-basename path is allowed and `a/bench.py` is mangled to `ench.py`.

Required tests:

- target `src/foo.py` rejects diff touching `other/foo.py`.
- `diff_touches_gate_files` detects `a/bench.py` when verify command includes `bench.py`.
- `diff_touches_gate_files` detects `a/build/test_gate.py` as a gate/test path.

Green implementation: normalize `a/` and `b/` prefixes exactly and compare repo-relative paths.

### Task 7: Campaign Evaluation Artifact Is Mandatory

Files:

- Create: `src/grounded_kernel/evaluation.py`
- Modify: `src/grounded_kernel/driver.py`
- Modify: `src/grounded_kernel/evolution/supervisor.py`
- Test: `tests/test_campaign_evaluation.py`

Red test command:

```bash
uv run python -m unittest tests.test_campaign_evaluation -v
```

Expected red result before implementation: no `.gkh/campaigns/<id>/evaluation.json` is written.

Required tests:

- A failed guided run writes evaluation with `diagnosis_correct=null`.
- A successful evolution run writes evaluation with verification receipt ids.
- A run where initial diagnosis differs from final root cause writes `diagnosis_correct=false` and a non-empty `correction`.
- Every supervisor return path includes `evaluation_path` in the returned dict.

Green implementation: add `CampaignEvaluation` builder/writer and call it from all terminal paths.

### Task 8: SQLite Connections Are Closed

Files:

- Modify: `src/grounded_kernel/evolution/export.py`
- Modify: `src/grounded_kernel/evolution/dream.py`
- Modify the actual leaking module if `tracemalloc` identifies a different source.
- Test: `tests/test_sqlite_resource_hygiene.py`

Red test command:

```bash
PYTHONWARNINGS=error::ResourceWarning uv run python -m unittest tests.test_sqlite_resource_hygiene -v
```

Expected red result before implementation: unclosed SQLite connection warnings become errors.

Green implementation: use `with sqlite3.connect(...) as conn:` plus explicit `conn.close()` in a `finally` when `VACUUM` or row factories require manual control.

### Task 9: Local Hooks Mirror CI Enforcement

Files:

- Create: `lefthook.yml`
- Test: `tests/test_local_hooks_config.py`

Red test command:

```bash
uv run python -m unittest tests.test_local_hooks_config -v
```

Expected red result before implementation: no `lefthook.yml` exists.

Required checks:

- Hook config runs `uv run python scripts/banned_patterns_lint.py`.
- Hook config runs `uv run python -m unittest discover -s tests`.
- Hook config references `scripts/verify-wiring.sh`.

Green implementation: add a minimal deterministic `lefthook.yml` with pre-commit and pre-push commands.

## Final Verification Gate

Run these commands from `/home/feanor/Projects/grounded-kernel`:

```bash
uv run python scripts/banned_patterns_lint.py
uv run python -m unittest tests.test_evolution_gate_candidate_execution tests.test_ledger_local_first tests.test_mechanical_ledger_strict tests.test_gate_path_scope_strict tests.test_campaign_evaluation tests.test_sqlite_resource_hygiene tests.test_local_hooks_config -v
uv run python -m unittest discover -s tests
PYTHONWARNINGS=error::ResourceWarning uv run python -m unittest tests.test_sqlite_resource_hygiene -v
```

Expected result:

- Banned-pattern lint reports zero production violations.
- New regression tests fail before implementation and pass after implementation.
- Full unittest discovery passes.
- ResourceWarning gate passes for the targeted SQLite hygiene tests.

## Review Checklist

- The gate rejects a plugin whose exported verb raises.
- The gate rejects a skill recipe with an unknown verb even when an existing registered skill passes.
- Local ledger verification passes without Atheneum when the local journal is valid.
- Local ledger verification fails when the local journal is corrupt.
- A generic test command cannot satisfy a specific episode `verify_cmd`.
- Same-basename out-of-scope file edits are rejected.
- Every campaign terminal path writes `evaluation.json`.
- Evaluation records distinguish wrong initial diagnosis from confirmed diagnosis.
- Local hooks exist and invoke the same core checks as CI.
