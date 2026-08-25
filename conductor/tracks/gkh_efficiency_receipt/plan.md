# Plan: GKH Efficiency Receipt

1. **Fail-first tests** — `tests/test_efficiency_receipt.py`: recall counting via event bus, INF semantics on zero keeps, honest-abstain cache telemetry, receipt schema.
2. **FR1** — event-bus subscriber in supervisor counting recall verbs per generation; extend generation record + learning-log schema (migration-safe: new columns default 0).
3. **FR2** — `efficiency.py` receipt builder + `gkh status --efficiency` CLI surface.
4. **FR3** — usage-extension capture in `llm.py` (pass-through of cache fields if present, abstain payload otherwise).
5. **FR4** — frozen 5-task battery under `tests/fixtures/efficiency_battery/` + `gkh eval efficiency-battery` CLI wiring through `opencode_eval`.
6. **Gate** — full unittest discovery green; receipt printed in final report with numbers from saved log files only.
