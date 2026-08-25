# Plan: GKH Intent-Routed Recall

1. **Fail-first tests** — `tests/test_intent_routed_recall.py` (mocked atheneum CLI transport): route→subcommand mapping, body-bounded payloads, navigate edge shape, per-route telemetry, catalog entries.
2. **FR1** — route verbs in kernel.py, each returning entity bodies within budget with honest abstention.
3. **FR2** — `k.navigate` wrapping `atheneum navigate` with typed-edge output shaping.
4. **FR3** — `RecallEvent.route` + efficiency receipt per-route counters.
5. **FR4** — VERBS catalog rewrite with intent-first one-liners.
6. **Gate** — full unittest discovery green; report numbers from saved log tail only.
