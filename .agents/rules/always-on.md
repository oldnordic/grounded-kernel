---
trigger: always_on
---

# grounded-kernel — always-on agent rules

Python grounded-execution kernel. Models write Python against kernel verbs;
the kernel executes real local CLIs and returns receipt-backed envelopes.

## Verification gates (run before claiming done)

- `.venv/bin/python -m pytest tests/ -q` — quote the real summary line
  (`/usr/bin/python` has no pytest; use the repo venv).
- New verb = new tests in `tests/test_kernel.py`, shown FAILING before the
  verb exists, then passing. Quote both runs.
- Live smoke against a real endpoint/CLI when the verb wraps one — quote the
  real payload, never a paraphrase.

## Architecture rules

- Verbs: one-line entry in `VERBS` (kernel.py) + a method returning
  `make_response(...)` with payload + receipts. Follow `navigate`
  (kernel.py:404) as the template.
- HTTP/LLM access goes through `src/grounded_kernel/llm.py` (env-configured:
  GKH_LLM_BASE_URL / GKH_LLM_API_KEY / GKH_LLM_MODEL). Never write a second
  HTTP client.
- `Kernel()` takes mandatory constructor args; use the `connect(...)` factory
  for live invocation.
- Stdlib only unless the dependency is already in pyproject.toml.
- Honest errors: every failure path returns a payload with `error` +
  `guidance`; never swallow, never fabricate success.

## Non-negotiables

- BANNED: `# TODO`, `# FIXME`, placeholder values, mocks outside tests,
  hardcoded success returns, dead code.
- Never `git push`. Commit per deliverable; the orchestrator reviews first.
