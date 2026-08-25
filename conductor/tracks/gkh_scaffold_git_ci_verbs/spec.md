# Track Specification: GKH Scaffold / Git / CI Verbs — Originate Work, Guarded Mutations, Digest Gates

## 1. Overview
GKH can process work orders but cannot cleanly *originate* work: new-project creation is ~10 raw `k.exec` calls with no structure, git access bypasses provenance via raw exec, and CI/gate output goes straight into context (the context-poisoning source the factory exists to avoid). This track adds three verb families with receipts and guardrails.

**Design constraint (hard):** GKH verbs and prompts stay lean. Reference points: Pi harness 1,352-char template; hermes-agent `prompt_builder.py` alone is 97 KB (user report: ~20k tokens to answer "hello"). Every verb added must justify its catalog line; the VERBS catalog itself is prompt mass — entries stay one line each. Usage of each new verb is telemetered (per the usability-telemetry principle, memory 942773) so we can see how the model actually behaves with them.

Depends on: observability pack (telemetry infrastructure) — landed. Nice-to-have after: intent-routed recall (in flight), pad_tier measured campaign.

---

## 2. Functional Requirements

### FR1: `k.scaffold` — New-Project Origination (`kernel.py`, new `plugins/scaffold.py`)
- `k.scaffold(name, path, lang="python"|"rust", verify_cmd=None)` — one receipted operation: create directory, `git init`, minimal manifest (pyproject.toml / Cargo.toml), README stub-free (title + purpose only, no placeholder prose), tests/ dir with one fail-first test, detect or set verify_cmd.
- **Registers the new project in the GKH registry** (`~/.gkh/registry.json`) so it is immediately queue-ready.
- Honest refusal on existing non-empty directory; never overwrites.
- Returns the repomap of the new project as proof.

### FR2: `k.git_*` — Guarded Git Verbs (`kernel.py`, new `plugins/gitops.py`)
- `k.git_status(path)`, `k.git_diff(path, staged=False)`, `k.git_log(path, limit=10)` — read-only, receipted.
- `k.git_commit(path, message, files=None)` — guarded: (a) refuses outside a registered repo or campaign worktree, (b) message is prefixed `gkh:` for provenance, (c) banned-pattern scan on staged diff before commit (todo!/unimplemented!/placeholder → refuse), (d) **no push verb exists** — push stays human. `k.git_push` is deliberately NOT implemented; the catalog does not mention pushing.
- Every mutation returns the post-commit `git log -1` + `git status` as proof.

### FR3: `k.ci` — Gate-with-Digest (`kernel.py`, new `plugins/ci.py`)
- `k.ci(path=None, verify_cmd=None)` — resolves repo from registry, runs its verify_cmd (or the repo's registered one), captures output to a log file, returns a COMPACT digest: pass/fail, test counts from the summary line, top-5 failure signatures (via existing `digest_failures` machinery), log path for deep reads. Never dumps the full log into context.
- Failure digest format is identical across repos so the mutator can consume it without per-repo parsing.

### FR4: Verb Usage Telemetry (extend `efficiency.py`)
- Per-verb counters (calls per campaign, per verb family) visible in `gkh status --efficiency`, so verb adoption/friction is measured like recall routes.

---

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs/placeholders; scaffold generates no placeholder prose; banned-pattern scan enforced in git_commit.
- **Fail-First TDD:** `tests/test_scaffold_git_ci.py` first: scaffold creates+registers+refuses-overwrite; git_commit guardrails (unregistered path refused, banned pattern refused, gkh: prefix, no push verb in catalog); ci digest compactness (output ≤ budget regardless of log size); per-verb counters land in receipt.
- **Leanness check (test):** total VERBS catalog size must not grow beyond +12 lines; each new entry ≤ 120 chars.
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite green.
- **Out of scope:** push/PR verbs, CI provider integrations (GitHub Actions API etc.), multi-repo scaffolding templates beyond python/rust.
