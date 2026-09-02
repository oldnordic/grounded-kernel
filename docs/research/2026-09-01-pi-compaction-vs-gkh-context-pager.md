# Distillation: Pi Compaction Machinery vs GKH ContextPager + Cold Store (2026-09-01)

Source: pi-mono v0.73.1 source read (Mario Zechner, cloned 2026-09-01 at
/home/feanor/Projects/pi-mono, `packages/coding-agent/src/core/compaction/*`,
`system-prompt.ts`, `agent-session.ts`) cross-read against GKH source at
7f076e86ea (`driver.py` ContextPager, `cold_store.py`, `plugins/context_manage.py`).
Trigger: James Layne video "Qwen3.8 27B: Same Model, Three Harnesses" (2026-08-28,
transcript /mnt/Taciboss/scratch/agent/sSySOPGNdjw-transcript.txt) — dsh > Pi > Hermes
on the same model; Pi cloned to understand why a minimal harness beats heavier ones.
Relevance: GKH's context_v2 thesis (window = attention budget; size-triggered
compaction; searchable cold store) now has a production-harness counterpart to
diff against. Both sides below are source-verified with file:line, not docs.

## 1. Trigger semantics

Pi (three triggers, `agent-session.ts:2126` `_checkCompaction` after `agent_end`):
- Threshold: `contextTokens > contextWindow - reserveTokens` (default 16384,
  `compaction.ts:235-238,134`). `contextTokens` is provider-usage-first
  (`compaction.ts:146-148`), chars/4 estimate only for trailing messages lacking usage.
- Reactive overflow: 26 regexes over provider error strings incl. llama.cpp/Ollama
  (`pi-mono/packages/ai/src/utils/overflow.ts:37-63`) + two SILENT-overflow heuristics
  (z.ai-style `stop+"usage>window"`, MiMo-style `length+zero-output+input>=99%`).
  Exactly ONE compact-and-retry, then it gives up loudly (`agent-session.ts:2166-2195`).
- Recoverable `stopReason:"length"` below intended maxTokens also compacts+retries once.

GKH (`driver.py:502-684`, `page_messages` before EVERY LLM call, `driver.py:1068`):
- Budget resolution: explicit arg > `GKH_CTX_BUDGET_TOKENS` > 75% of probed server
  `n_ctx` (`/props`, cached per URL, `llm.py:61-99`) > local 24000 / remote 48000
  (`driver.py:484-498`). Pure chars/4 estimation everywhere (`driver.py:504`).
- No reactive path: the pager is the only control; a provider overflow error is not
  regex-classified into a compact-and-retry.

-> Steal for GKH: Pi's provider-usage-first token counting (chars/4 underestimates
code/tokenizer drift; Pi only estimates the tail) and its overflow-regex pack +
one-shot compact-and-retry as a BACKSTOP for endpoints where /props lies (WSL2 silent
spill lesson, 2026-08-24-qwen38-27b-real-test-distillation: /health != serving health).

## 2. What survives compaction

Pi: LLM-written structured summary (fixed sections Goal / Constraints / Progress /
Key Decisions / Next Steps / Critical Context, "preserve exact file paths, function
names, error messages", `compaction.ts:467-498`), ITERATIVELY updated on later
compactions via `<previous-summary>` merge (`compaction.ts:500-539`), plus
deterministically-computed `<read-files>`/`<modified-files>` lists appended OUTSIDE
the LLM (`utils.ts:29-82`). Tail kept verbatim up to `keepRecentTokens=20000`
(`compaction.ts:135`), cut never mid-tool-call (`compaction.ts:308-321`), think blocks
pass through to the summarizer AND survive in the kept tail.

GKH: ZERO LLM calls. Mechanical cards: system+task pinned verbatim; last 2 turns
full-fidelity; intermediate turns become `[Why]:` (first 120 chars of `<thought>`) +
full first code block, or `[Plan]:`; k.read results -> typed read cards (400-char
content cap, `driver.py:574-596`); exec stdout/stderr -> head-200+tail-200
(`driver.py:607-615`); reasoning retained verbatim UNTIL budget forces compaction
(`driver.py:506-515`, justified by OpenAI ARC-AGI-3 13.3%->38.3% reasoning-retention
result). Single observation hard-capped at min(budget/2, 4096) tokens, tail-kept
(`driver.py:686-695`).

-> The core divergence: Pi buys summary QUALITY with one LLM call per compaction
(input = full serialized history; ~13k max output; cache writes deliberately disabled
as one-off traffic, `compaction.ts:586-593`). GKH pays nothing and accepts mechanical
fidelity loss, compensating with STRUCTURE (typed cold-store graph) instead of prose.

## 3. Post-compaction recall (the biggest difference)

Pi: compacted entries remain in the JSONL session tree (lossless on disk) but are
gone from the MODEL's context; NO agent-facing retrieval tool. Only the deterministic
file lists preserve re-readable paths; truncated bash outputs keep a `fullOutputPath`
on disk (`messages.ts:94-96`). The user can `/tree`-navigate back; the model cannot.

GKH: every compacted turn becomes a typed cold-store node (file|symbol|command|patch|
observation|error; edges searched|found|read|patched|tested_by|read_to_patch|...,
`cold_store.py:18-44`), model-recallable mid-episode via `k.recall(topic, budget)`
(hand-rolled lexical scoring, `cold_store.py:155-240`) and `k.recall_thread`.
Compaction injects a NON-NEGOTIABLE recall mandate (`driver.py:638-646`), a
post-compaction amnesia detector fires (`detectors.py:224-261`), and the read-refusal
law is RESET at compaction so the harness never punishes the model for harness-caused
forgetting (`driver.py:630-636`).

-> Pi treats compaction as view-management for the user; GKH treats it as a
page-out the model must survive. For autonomous unattended runs (GKH's forever mode),
Pi's design would silently strand the model; GKH's is built for exactly that case.
Caveat: GKH cold-store observation payloads cap at 1500 chars (`cold_store.py:274`) —
the graph is lossless, the bytes are not.

## 4. Control surface

Pi: user knobs (compaction.enabled/reserveTokens/keepRecentTokens, `/compact`,
`settings-manager.ts:104-105,829-867`), extension hooks can REPLACE the summarizer
(`session_before_compact`, `agent-session.ts:1966-2001`). The MODEL gets nothing.

GKH: the model gets `context_manage` verbs (pin/unpin/demote/summarize-request,
`plugins/context_manage.py:144`) — NARROWING-ONLY: budget widening refused and
receipted (`context_manage.py:188-198`), cross-session refused, no-op demotions
refused. Honest unavailability when no backend (`context_manage.py:58-77`).

## 5. Session tree / branch summarization (Pi-only concept worth noting)

Pi sessions are parent-linked JSONL trees; navigating away from a branch summarizes
ONLY the abandoned branch (tool results excluded, budgeted backwards-fill,
`branch-summarization.ts:108-146,253-285`) and it deliberately crosses prior
compaction boundaries so nothing is double-lost. GKH's analog is the generation
lineage (evolution supervisor), not conversation branching — no direct equivalent,
not obviously needed: GKH episodes are linear by design.

## 6. Audit finding during this cross-read (honesty correction)

Two GKH claim gaps surfaced by reading the code instead of the changelog:
1. The MechanicalTaskLedger 4-line status card (`render_status_card`,
   context_graph.py:116-134) is exercised ONLY in tests — never injected into the
   production prompt; `check_done_validity` (context_graph.py:107-114) has no driver
   caller. Premature-DONE refusal in production is instead implemented by re-running
   verify_cmd on DONE claims (driver.py:1234-1243,1277-1288). The changelog entry
   "pinned 4-line status card on every turn" (088125604f) describes the SPEC
   (conductor/tracks/gkh_mechanical_ledger_and_forgiveness/spec.md:15-22), not the
   shipped wiring. Kimi's 2026-09-01 session claim to the user repeated the changelog
   version — corrected here.
2. `context_manage`'s default segment store is a hardcoded in-memory demo map
   (`context_manage.py:82-101`) — the verb surface is a policy seam, not wired to
   the real pager.

Both are the same species as the llama-rs 2026-09-01 audit gaps: mechanism real,
wiring claimed-but-absent. GKH's own `verify-wiring.sh` gate (75ed02d68e) predates
these two modules; they should be added to its orphan-refusal list.

## Epistemics

- Both sides were read from source by independent subagents with file:line citation
  requirements; no docstring or changelog claim was trusted without a call-site check
  (which is exactly how §6 fell out).
- The Layne video verdict (dsh > Pi > Hermes, same model) is n=1 per cell and
  task-flipped (Hermes beat Pi on the website task). Use as hypothesis, not ranking.
- Pi's "low thinking level wins on Qwen3.8-27B" observation (video) + Pi's default
  being `medium` (`defaults.ts:3`) + Pi's `thinkingLevelMap` synthesizing levels the
  model lacks (`model-config.ts:56-63`) = harness-level effort control is already
  silently reshaping model behavior. Supports GKH's phase-graded reasoning effort
  (f50e8d0f11) being EXPLICIT and endpoint-aware rather than remapped invisibly.
