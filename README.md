# Grounded Kernel Harness (GKH)

A model-agnostic harness where the LLM writes Python against a small verb API;
the grounded Rust kernel (`magellan`, `atheneum`, `git`, `cargo`) executes.
The model never sees the CLI. Authoritative spec:
`~/Projects/.planning/kernel-harness-spec.md`.

**Status: v0 scaffold + real core. Early, partially verified software — not
production-ready.** The six v0 verbs below really execute the local CLIs and
are covered by real end-to-end tests. Deliberately **not** in v0 (spec says
v0.2+; the architecture leaves room for them): auditor subagents,
`learn_skill`, `record`/`audit`, ledger hash-chaining/evolution, `navigate`,
`cfg`, `spawn`.

## The four pillars

1. **SMART** — leverage, not raw material. `investigate(symbol)` returns a
   composed packet (definition + callers + callees) in ONE call. `recall`
   checks atheneum memory before any recompute.
2. **TOKEN-CHEAP** — budgets are kernel-enforced. Every verb takes `budget=`;
   oversized payloads are truncated with an explicit `truncated: true`
   marker and a note explaining what was dropped. Every response carries
   `token_estimate` (a `len(json)//4` heuristic, labeled as an estimate).
3. **NOT OVERWHELMING** — the narrow waist. ~6 verbs, one per intent, from
   the AGENTS.md *workflows* — not from CLI flag lists (a 1:1 flag
   passthrough is an explicit failure mode). Defaults are policy: unified DB
   paths, depth limits, gate order. Errors teach: an unknown verb raises a
   message listing every valid verb with one-line usage.
4. **HONEST** — evidence by construction. Every response carries a
   `Provenance` object (exact argv of every command run, timestamp, DB
   paths, git HEAD). `Provenance` is a required constructor field with
   receipt-type validation, so a response without provenance cannot be
   constructed. `verify()` is the only path to "done" and returns receipts
   with raw output. `rerun(receipt)` re-executes a recorded command and
   diffs the result — the subagent-results-are-not-accepted-until-re-run
   protocol as one verb.

## Verbs (v0)

```python
from grounded_kernel import connect

k = connect("magellan")                    # or connect("/path/to/db"); cwd= for repo ops
k.investigate(symbol, budget=400)          # find + refs in/out, one packet
k.impact(symbol, depth=3, budget=400)      # context impact + affected (blast radius)
k.review_changes(repo=None, depth=2)       # git diff -> changed symbols -> minimal read set
k.verify(scope="narrow", repo=None)        # cargo fmt --check / check --all-targets / test --lib
k.recall(topic, budget=300)                # atheneum search + decision-thread walk
k.rerun(receipt)                           # re-execute a recorded command, diff results
```

Plus the public helper `k.map_hunks(hunks, repo, depth)` (the symbol-mapping
stage of `review_changes`, exposed so it is testable without manufacturing
git state).

Resolution convention: project name `X` -> `~/.magellan/X/X.db`. atheneum DB
defaults to `~/.atheneum/atheneum.db` and is only ever accessed via the
`atheneum` CLI. No MCP; all tools are subprocessed with timeouts
(`timeout=60s` default, `gate_timeout=900s` for the verify gate).

## Design notes for v0.2+ growth

- `VERBS` is a single registry dict; new verbs register there and become
  part of the "errors teach" output automatically.
- All responses funnel through `make_response()`, so budget enforcement and
  provenance attachment cannot be forgotten by a new verb.
- `CommandReceipt` is the ledger atom: `rerun` already consumes receipts
  from any prior response; the auditor pair and claims-audit can be built
  on the same objects without changing v0 verb semantics.
- `rerun` comparison is structural JSON with declared volatile keys
  (`execution_id`, `timestamp`) stripped; byte-exact otherwise. The
  normalization is printed in every rerun response.

## Tests

Real tests, no mocks: they call the real CLIs against the real unified
magellan DB and atheneum DB. Requires those DBs and the CLIs on PATH.

```bash
cd ~/Projects/grounded-kernel
PYTHONPATH=src /home/feanor/Projects/.venv/bin/python -m unittest discover -s tests -v
```

21 tests, ~16s. The `verify` gate path was additionally validated manually
against a scratch cargo project (`verdict: pass`, 3 receipts).
