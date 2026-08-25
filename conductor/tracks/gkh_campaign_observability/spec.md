# Track Specification: GKH Campaign Observability Pack — Transcripts, Recall Visibility, Live Telemetry, Compaction Mandate

## 1. Overview
GKH currently cannot answer "what is the model actually doing" during a campaign: the evolution loop persists no message transcripts, recall telemetry is a single undifferentiated counter, the efficiency receipt sums all of history (one 9-hour campaign swamps everything), and — confirmed by code inspection — post-compaction the model receives no signal that its earlier turns were moved to cold store, so it cannot know there is anything to recall. This track adds campaign observability end-to-end and fixes the post-compaction recall blindness, with measurement to prove the fix changes behavior.

Confirmed root causes (cite on touch):
- `driver.py:124` `ContextPager.page_messages` compacts intermediate turns into a history card and records them to cold store (`driver.py:159`) but injects NO post-compaction directive.
- No transcript persistence in the evolution loop; `gkh_traces.db` holds command samples only.
- `supervisor.py:418-425` recall subscriber counts all recall verbs as one bucket: driver auto-recall (turn-start, `driver.py:394-417`) is indistinguishable from model-initiated recall.

---

## 2. Functional Requirements

### FR1: Per-Generation Transcript Persistence (`driver.py`, `evolution/supervisor.py`)
- The driver already holds the full `messages` list per generation. Persist it per generation to `transcripts/<campaign_id>/gen_NNN.jsonl` (one JSON object per message: role, content, turn, estimated tokens).
- Include the compaction events: when `page_messages` compacts, append a marker entry `{type: "compaction", turns_moved: N, cold_store_refs: [...]}`.
- Transcripts are append-only artifacts; excluded from git via .gitignore.
- Greppable: one file per generation, no interleaving across generations.

### FR2: Recall Visibility Split (`supervisor.py`, `kernel.py`, `efficiency.py`)
- Distinguish DRIVER auto-recall (turn-start `k.recall`/`k.recall_rules` from `driver.py:394-417`) from MODEL-initiated recall (recall verbs appearing in the model's own tool calls). Mechanism: tag the event origin (driver sets a flag on the event bus emission context, or emit `RecallEvent(origin="driver"|"model")`).
- Record three states for auto-recall: `fired`, `returned_nothing` (payload unavailable or empty results), `injected` (N tokens into prompt). Today's counter conflates these.
- Efficiency receipt gains: `auto_recall_injection_rate`, `model_recall_calls_per_generation`, `recall_empty_rate`.

### FR3: Per-Campaign Live Telemetry (`efficiency.py`, `cli.py`)
- Scope the efficiency receipt by `campaign_id` (learning-log schema already distinguishes runs; add campaign scoping to receipt queries). Default = latest campaign; `--all` reproduces today's aggregate.
- `gkh status --efficiency --live`: while a campaign is in flight, show tokens-so-far, keeps, gate passes, running tokens_per_kept_mutation, recall rates — from the learning log without touching the running process.

### FR4: Post-Compaction Recall Mandate + GCOT Amnesia Detector (`driver.py`, `detectors.py`)
- When `page_messages` actually compacts (NOT the under-budget path), append to the history card a directive, verbatim intent: "CONTEXT COMPACTED: N earlier turns were moved to cold store. If you do not have full understanding of earlier work, query past context via k.recall_thread / k.recall before proceeding. This is non-negotiable." Exact wording may be tuned; the three required elements are (a) compaction happened, (b) cold store holds it, (c) mandate to query.
- New GCOT detector `detect_post_compaction_amnesia` in `detectors.py`: fires when, after a compaction marker, the model re-issues `k.read` on paths already read earlier in the campaign (duplicate-read tracer from campaign state), or produces uncertainty language ("I don't have", "unclear what was done", "cannot see earlier") without a subsequent recall verb in the same turn. Steer = re-issue the mandate.
- Mandate injection and detector counts are themselves telemetered (mandates_injected, amnesia_steers per generation).

---

## 3. Non-Functional & Quality Contract
- **Anti-Cheat Floor:** zero stubs, zero placeholders, no suppressed warnings. Telemetry numbers from recorded data only.
- **Fail-First TDD:** `tests/test_campaign_observability.py` first: transcript file written per generation with compaction markers; origin split counts driver vs model recall correctly; receipt campaign scoping returns per-campaign numbers; mandate text appears in the paged prompt only when compaction actually fired; amnesia detector fires on duplicate-read-after-compaction fixture and does NOT fire on normal operation.
- **A/B readiness:** the mandate must be toggleable (env `GKH_COMPACTION_MANDATE=0`) so campaigns can measure mandate-on vs mandate-off.
- **Frozen verify_cmd:** `.venv/bin/python -m unittest discover -s tests` — full suite green (currently 346).
- **Out of scope:** changing compaction policy itself (what gets compacted, budget sizes), changing recall ranking, any LLM prompt restructuring beyond the mandate directive.
