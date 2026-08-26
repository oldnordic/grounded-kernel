# Plan: GKH GCOT Telemetry + Doom-Loop Escalation

1. **Fail-first tests** — `tests/test_gcot_telemetry.py` per FR1-FR4.
2. **FR1** — `GCOTInterventionEvent` + emission at every detector fire + transcript markers + learning-log column.
3. **FR2** — 3-turn post-steer watcher in driver; outcome classification; receipt GCOT section.
4. **FR3** — read_counts tracker; stage-2 refusal payload on 3rd read; stage-3 hard directive after 2 ignored steers.
5. **FR4** — per-origin empty counters (driver/model), migration-safe columns, proper injection-rate formula.
6. **Gate** — full unittest discovery green, log saved, numbers from log tail only.
