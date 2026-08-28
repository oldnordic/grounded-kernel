# Trace Labeler Spec — Outcome-Grounded Router Supervision

Status: ACTIVE (2026-08-29)
Origin: discovery `1009204` — the BitReuse 2-bit CPU routers (5M exists,
50M not needed) route GKH verbs; training data comes from GKH's own
self-evolving loop. Agreed constraint: **labels are outcome-grounded, never
self-assigned**.

## One-line

A tool that converts raw GKH execution traces into verb-labeled training
rows for the BitReuse router, where every label is justified by a verified
episode outcome — gate receipt, campaign status, or QA verdict — and
everything unverifiable is excluded and counted, never guessed.

## The failure mode this spec exists to prevent

Self-training on self-generated traces is an echo chamber: a router trained
on "which verb the model picked" learns its own biases back. Worse, before
honesty remediation H1/H2, campaign statuses and receipts could be
fabricated — which would have written poisoned labels at scale. The
labeler's entire design follows from one rule:

> A label is a claim about what worked. Claims need receipts.

## Inputs (verified formats, 2026-08-29)

| Source | Path | What it provides |
|---|---|---|
| Real traces | `data/router_dataset/traces_real.jsonl` (117 rows, keys: `id, kind, prompt, response, certified, holdout`; **no verb field**) | The episodes to label |
| Evolution log | `<cwd>/evolution_log.db` (organisms table: `task_id, status, fitness, patch_diff, …`) | Per-generation resolution status (`status == "resolved"`) |
| Ledger | `<cwd>/results.tsv` (schema: `commit, score, status, complexity_delta, description`) | keep/discard outcomes |
| QA receipts | `qa_receipt_*.md` / `QAResult.command_receipts` | Gate exit codes, PASS/FAIL verdicts |
| Verb vocabulary | `data/router_dataset/vocab_verbs.json` (69 verbs) | Label space |

## Labeling rules (strict)

1. **Outcome first.** An episode is eligible only if its outcome is
   verified by at least one of: organism `status == "resolved"`,
   `results.tsv` row with `status == "keep"`, or a QA/gate receipt with
   exit code 0. No verified outcome → the trace is excluded and counted in
   `report.excluded_unverified`. Never label from an unverified episode.
2. **Verb chain from receipts, not from prose.** The label is the ordered
   verb sequence extracted from the episode's command receipts
   (`provenance.commands` / `QAResult.command_receipts`) or, failing that,
   parsed `k.<verb>(...)` calls in the assistant turns. The primary label
   is the FIRST verb in the chain (routing decision at episode start);
   the full chain is stored as `verb_chain` for later multi-step training.
3. **Certified-calc ground truth.** Any episode where the memoria plugin
   returned `certified: true` yields a confirmed positive `calc`/`solve`
   routing example regardless of campaign outcome — the certificate IS the
   outcome.
4. **Known confusion class probe.** Arithmetic-shaped prompts routed to
   non-calc verbs are flagged into `report.confusion_probe` (the live
   misroute "compute 15% tip on 84.50 exactly" → `status` is the reference
   case) so each training run can measure whether it closes.
5. **No fabrication.** If verb extraction finds nothing, the row is
   excluded and counted in `report.excluded_no_verbs`. The labeler never
   invents a verb.

## Output

- `data/router_dataset/labeled_real.jsonl`: one row per labeled trace —
  `{id, prompt, verb, verb_chain, outcome_evidence: {source, reference},
  holdout, certified}`.
- `data/router_dataset/label_report.json`: counts — `input_traces`,
  `labeled`, `excluded_unverified`, `excluded_no_verbs`, per-verb coverage
  delta vs `vocab_verbs.json`, `confusion_probe` hits.
- Merging into `train.jsonl`/`val.jsonl` is a separate, explicit step
  (dedup by prompt hash; holdout rows never enter train). The labeler
  itself only produces `labeled_real.jsonl` + report.

## Non-goals

- No relabeling of the synthetic 13,800 rows (they carry their own
  generation-time labels; this tool exists for real traces).
- No model training — output stops at labeled data + report.
- No changes to trace collection.

## Bars (pre-registered)

1. Fail-first: tests written against the un-built tool fail for the stated
   reason; pass after implementation.
2. Unit tests: outcome-gate eligibility (resolved/keep/qa-pass accepted;
   unverified excluded), receipt-based chain extraction, certified-calc
   shortcut, confusion-probe flagging, dedup behavior.
3. Integration test on the real 117 traces: runs end-to-end, produces both
   artifacts, and `labeled + excluded_unverified + excluded_no_verbs ==
   input_traces` (conservation — nothing silently dropped).
4. Report honesty: every count in `label_report.json` recomputed from the
   output file in the test, not trusted from the tool's own counters.
5. Gate green: `python -m unittest discover -s tests` OK; banned-pattern
   scan clean; CHANGELOG receipt with `git diff --numstat`.

Verdicts: exactly PASS / FAIL / INCONCLUSIVE.
