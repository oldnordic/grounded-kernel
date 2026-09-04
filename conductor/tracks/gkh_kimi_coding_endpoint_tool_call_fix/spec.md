# Kimi `kimi-for-coding` Endpoint Tool-Call Compatibility Fix

## Context

Real, confirmed tonight: GKH's `complete()` (bare urllib client, `src/grounded_kernel/llm.py`) hit a real HTTP 400 against `https://api.kimi.com/coding/v1` (real, valid, working key confirmed via three independent clients: opencode, Hermes, Pi) -- real console evidence showed the model attempted a tool call with a hallucinated, malformed "URL" ("the repo for the contents of the path"), even though `complete()` explicitly sends `tools=None`. opencode, using the SAME key against the SAME endpoint, works cleanly with zero errors (`opencode run --model kimi-for-coding/k3 "reply with exactly: OK"` -- real, clean "OK" response).

This directly blocks two real, standing gaps: (1) the Phase 5 reviewer gate has never been exercised end-to-end with real credentials against this endpoint, (2) the per-phase LLM routing work (commit d94dea3786) has real, working credential-resolution plumbing but no real, working client to actually use them against this specific endpoint.

## Goal

Real investigation first: determine WHY `kimi-for-coding`'s endpoint attempts a tool call despite `tools=None` being sent, and how opencode's real client avoids this (different request shape, different headers, an explicit "no tools" signal beyond an empty/null tools array, or something else). Then implement a real, minimal fix to `complete()` so GKH's own reviewer gate (and any other GKH caller) can use this endpoint reliably.

## Non-goals

Not switching to a different Kimi endpoint/provider as the fix (that's a real fallback if this proves unfixable, not the first move). Not touching opencode itself.
