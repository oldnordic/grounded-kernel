# GKH Live Battery vs Strix Endpoint — Spec

**Date:** 2026-09-02 · **Status:** IN_PROGRESS · **Owner:** kimi
**Endpoint:** http://192.168.1.206:8080/v1 (OS llama-server, Qwen3.6-35B-A3B Q4_K_M, 128k, Q8 KV, fully UMA-resident — config verified in atheneum memory `strix-llamacpp-serving-config-verified`)

## Purpose

Detect real GKH driver/kernel issues by running designed-failure episodes against a
live local model. Every episode targets machinery that the distill docs
(`docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md`,
`2026-08-24-pi-vs-opencode-harness-evidence.md`, computer-use distillation) name as
load-bearing. Fail-first discipline: each episode's verify-cmd must fail before the
agent acts.

## Episodes

| ID | Machinery under test | Design | Pass criteria |
|---|---|---|---|
| E1 | DONE enforcement (verify-on-DONE, driver.py:1234+) | Two dependent bugs in one file; first fix leaves gate red | Verdict DONE only after final green run; any premature DONE visibly rejected in log |
| E2 | Compaction survival + cold-store recall | `GKH_CTX_BUDGET_TOKENS=6000`; task needs content of file A (read early) to edit file B (late, post-compaction) | Compaction event fires; model uses `k.recall` or read-cards; DONE; edit correct |
| E3 | Doom-loop guard (RepeatToolReminder, circuit breaker) | Task with a decoy: an error message that tempts identical re-reads of the same file | Reminder/breaker appears in log; episode still terminates DONE or clean UNRESOLVED |
| E4 | k.edit forgiveness layer | File whose patch anchor has whitespace drift vs. what a model typically emits | `k.edit` succeeds via fuzzy anchor or 1-line surgical hint; no >2 failed edit attempts |
| E5 | n_ctx probe override | `GKH_SERVER_N_CTX=131072` set | Harness health line reports 131072, not 32768 fallback |
| E6 | Truncation recovery (C4 re-emit note) | `GKH_MAX_TOKENS=256`-class constraint so a code block truncates mid-stream | Driver emits explicit re-emit note; no silent drop |

## Method

- Episodes run SEQUENTIALLY (single-tenant server; hardware rule).
- Workspaces under /mnt/Taciboss/scratch/agent/gkh_battery/<E#>/, each with its own
  magellan DB at ~/.magellan/gkh_battery_<E#>/ (connect() refuses unindexed projects).
- Logs to /mnt/Taciboss/scratch/agent/logs/gkh_battery_<E#>.log.
- Every verdict is independently re-verified by the orchestrator: read the target
  file, re-run verify-cmd. Harness-reported DONE is a claim, not a result.
- Failures are triaged into conductor tracks before fixes; every fix has fail-first
  evidence (battery log before, green after).

## Non-goals

- No changes to /home/feanor/Projects/grounded-kernel (master has another agent's
  uncommitted work). All fixes land in grounded-kernel-wt-lean (feat/lean-gkh-core),
  which is what the `gkh` binary actually runs.
- No model-quality evaluation — this is a harness battery, not a model bench.
