# Spec — Track: GKH Software Factory (loop → factory)

## Goal
Turn the proven GKH evolution loop into a general automatic software factory:
work orders in (conductor tracks), verified software out, on any registered repo,
with the same discipline the loop already proved (fail-first, frozen gates,
receipts, adversarial audit, orchestrator reproduction before commit).

## Invariants (frozen — no softening mid-track)
- Every phase has fail-first tests (seen failing before implementation).
- QA phase must be able to FAIL a doctored deliverable in a synthetic test (proof of teeth).
- No deliverable is committed without orchestrator reproduction of its gate.
- Repo policy gates stay green: python -m unittest discover -s tests (>= 297 baseline).
- No stubs/TODOs/placeholders/suppressed warnings anywhere in the diff.
- Single local LLM endpoint (llama-server Qwen3.6) for all agent phases; zero cloud quota.

## Phases & acceptance bars
P1 `gkh pipeline` spine: Director→Investigator→Mutator→QA with handoff_manifest.json
   and context reset per phase. Bar: synthetic end-to-end task produces manifest,
   watched-fail-first gate, mutations, QA receipt.
P2 Work-order intake: `gkh queue` consumes conductor/tracks spec (READY→IN_PROGRESS→DONE/FAILED).
   Bar: drop-in spec executed end-to-end with status transitions recorded.
P3 Repo registry: name→path→verify-cmd/env registry; pipeline --repo <name>.
   Bar: identical track executed against two registered repos.
P4 QA-as-phase: independent gate re-run + banned scan + symbol grep + SHA-256 receipts.
   Bar: QA fails a planted doctored deliverable; passes the real one.
P5 (optional, later) Escalation routing: per-phase model profile (local vs frontier).

## Non-goals
No web UI. No multi-tenant/cloud orchestration. No changes to the proven evolve loop core
(supervisor.py mechanics stay as-is; the factory wraps, never rewrites).
