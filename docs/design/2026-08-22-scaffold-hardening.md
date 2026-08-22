# GKH scaffold hardening: verdict-case bug + multi-call repetition fingerprinting

Date: 2026-08-22
Status: pre-implementation spec (bugfix scope)
Context: GKH will serve as the supervision scaffold for small-model
tool-use loops (memoria second-brain program). Two defects in the
current driver/kernel undermine that role. Found by codebase audit
2026-08-22.

## Bug 1 — GCOT intervention feedback never settles (live)

`Kernel.settle_interventions` accepts only lowercase
`"pass"/"fail"/"rejected"` (kernel.py:1577, 1591). The driver passes
uppercase `"PASS"/"FAIL"` (driver.py:549, 575). The invalid-verdict
branch fires, the return is swallowed by the driver's try/except
(driver.py:546-561), so **rule-utility feedback from live runs never
settles** — the GCOT intervention ledger cannot learn which rules
work. Tests only exercise lowercase, so the suite is green while the
live path is dead.

**Fix (frozen):** normalize case at the `settle_interventions` entry
(accept both casings; canonical internal form lowercase). The driver's
call sites are NOT changed (they reflect the design doc's casing —
docs/design/2026-08-20-live-rule-guided-gcot-driver.md). Fail-first: a
test that settles with uppercase "PASS" through the same call shape
the driver uses must show the feedback landing (utility updated),
seen failing against the current code.

## Bug 2 — RepeatToolReminder fingerprints only the first call per block

`driver.py:224` keys repetition tracking on `calls[0]` — a code block
containing multiple different k-calls evades the detector entirely,
and a block whose first call varies but a later call repeats also
evades it. For the scaffold role (small models loop on repeated tool
calls — measured: identical CALC re-emitted 184–439× in memoria
phase34 probes), the detector must see every call.

**Fix (frozen):** fingerprint ALL k-calls in each executed block, not
just the first; repetition counting per (verb, args) pair unchanged
(notice at 2, hard intervention at 3). Fail-first: a block
`k.read("a"); k.read("b"); k.read("b"); k.read("b")` must trigger the
hard intervention for `read("b")` — currently invisible to the
detector.

## Also in scope (trivial)

- `API.md:86` documents `recipe: list[str]`; the code takes
  `list[dict]` with `{"verb", ...}` steps (skills.py:86-104). Fix the
  doc to match the code.

## Explicitly out of scope

No new detectors, no behavior changes to thresholds (2/3 notice/hard),
no refactors. The live-model smoke is a separate step after this lands.

## Verification gates

- `pytest tests/ -q` green (baseline: 217 passed, 3 subtests).
- Fail-first evidence quoted for both bugs (failing test output before
  the fix, passing after).
- `git diff` touched files: kernel.py, driver.py, API.md,
  tests only.
