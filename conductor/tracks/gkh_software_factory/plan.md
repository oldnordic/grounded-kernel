# Plan — GKH Software Factory

## P1 — `gkh pipeline` spine (est. 1 day)
1. src/grounded_kernel/pipeline.py: dataclass HandoffManifest {spec_path, verify_cmd, targets, bars, fail_first_receipt, repo}.
2. Phases as separate agent episodes (context reset = fresh episode per phase; state ONLY via manifest):
   - Director: if no spec given, draft spec skeleton into conductor/tracks/<slug>/spec.md (or pass-through when provided).
   - Investigator: magellan/context queries for target selection + scaffold fail-first test + RUN it and capture the failing output into manifest.fail_first_receipt (mandatory: gate must be seen failing).
   - Mutator: existing evolve_solution(_forever) with manifest.verify_cmd + targets + rotation + max_iterations.
   - QA: P4 implementation (below).
3. cli.py: `gkh pipeline --spec <path>|--task "<text>" --repo <name> [--max-iterations N]`.
4. Fail-first: tests/test_pipeline.py — synthetic repo task (toy rust file + toy gate): assert manifest fields, fail-first receipt present, mutation committed, QA receipt written.

## P2 — Work-order intake (est. 0.5 day)
1. conductor/tracks/<slug>/metadata.json gains status: READY|IN_PROGRESS|DONE|FAILED (+ receipts path).
2. `gkh queue [--once]` scans tracks with READY, runs P1 per spec, transitions status.
3. Fail-first: queue test with two fixture specs; assert order + transitions + receipts.

## P3 — Repo registry (est. 0.5 day)
1. src/grounded_kernel/registry.py + ~/.gkh/registry.json: name → {path, verify_cmd, env}.
2. cli: `gkh registry add <name> <path> [--verify-cmd ...]`, `gkh registry list`; pipeline --repo.
3. Fail-first: run same fixture track against two fixture repos; assert both receipts.

## P4 — QA-as-phase (est. 0.5 day)
1. src/grounded_kernel/qa.py: re-run verify_cmd fresh; banned-pattern scan of diff; symbol-existence grep for every file:line the report cites; SHA-256 of deliverables; verdict PASS/FAIL/INCONCLUSIVE.
2. Teeth proof (fail-first): fixture doctored deliverable (passing gate but banned pattern + fabricated citation) MUST be failed by QA; the real one must pass.

## P5 — Escalation routing (LATER, optional)
Per-phase model profile (GKH_LLM_BASE_URL per phase; local for investigator/mutator, frontier for director/qa when economics allow).

## Execution order & verification protocol per phase
P1 → P4 (QA needed by P1's spine) → P2 → P3 → (P5 later).
Per phase: implement → fail-first suite → full gate (>=297) → adversarial subagent audit with hashes → orchestrator reproduces (gate + one live command) → THEN user-authorised commit.
## Risks
- Pipeline phase-context leakage (mitigate: manifest-only state, phases can't read each other's context).
- QA theater (mitigate: the doctored-deliverable teeth proof is mandatory, not optional).
- Registry cwd bugs (mitigate: all subprocesses get explicit cwd; test asserts paths).
## Do NOT
Do not touch supervisor.py core mechanics, do not add cloud deps, do not skip the watch-it-fail requirement, do not commit without user authorisation.
