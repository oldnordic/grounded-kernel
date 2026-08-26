# Plan: GKH Plan-Driven Queue

1. **Fail-first tests** — `tests/test_plan_driven_queue.py` per FR1-FR4.
2. **FR1** — `depends_on` in metadata + READY gating + BLOCKED rendering + cycle detection.
3. **FR2** — `type` field + per-type stage checks in pipeline.py.
4. **FR3** — dependency-ordered execution, halt-on-failure, `--plan`, `--dry-run`.
5. **FR4** — plan receipt (phases, tokens, wall time, tokens_per_kept_mutation).
6. **Gate** — full unittest discovery green; numbers from saved log tail only.
