# Plan: GKH Native Tool-Calling Mode

1. **Fail-first tests** — `tests/test_native_tool_calling.py` (mock server): native parse, streaming assembly, fallback, scoped schemas, code-block unaffected.
2. **FR1** — llm.py tools transport (request tools+tool_choice, response/streaming parse, capability probe + cache).
3. **FR2** — tool_schemas.py deriving scoped per-phase schemas from the verb registry.
4. **FR3** — driver execution bridge: native tool_calls through the same verb dispatch/receipts/events; ordered multi-call execution.
5. **FR4** — fallback chain + tool_mode recording in generation record + receipt.
6. **Gate** — full unittest discovery green; then the phase1a E2E campaign as documented proof.
