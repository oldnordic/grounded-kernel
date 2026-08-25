# Plan: GKH Scaffold / Git / CI Verbs

1. **Fail-first tests** — `tests/test_scaffold_git_ci.py` per FR1-FR4 + leanness check on the VERBS catalog.
2. **FR1** — `plugins/scaffold.py`: create → git init → manifest → fail-first test → registry add → repomap proof.
3. **FR2** — `plugins/gitops.py`: read verbs + guarded commit (registered-repo check, gkh: prefix, banned-pattern scan, proof payload). No push verb.
4. **FR3** — `plugins/ci.py`: registry-resolved gate run → log file → compact digest via digest_failures.
5. **FR4** — per-verb counters in efficiency receipt.
6. **Gate** — full unittest discovery green; report numbers from saved log tail only.
