# DeepSeek Harness — One-Week User Report Distillation

**Source:** Video, youtube `UsfCe5fJK6A` (user report, one week of daily dsh use, side-by-side vs Claude Code with the SAME models).
**Date:** distilled 2026-08-25 from full transcript (`2026-08-25-dsh-user-report-transcript.txt` in llama-rs/docs/research/ — filed there for lack of a better home; content is GKH-relevant).
**Note:** auto-captions garble "DeepSeek Harness" as "Deep Sea Carness", "Claude Code" as "Cloud Code", "Codex" as "Codeex" — normalized throughout.

## Measured A/B findings (same model both sides, his own repeated tests)

1. **Retrieval speed is harness-owned.** "Find that project from last week" over his large personal wiki: dsh ~50s vs Claude Code 5+ min, same model, repeated trials. Excel-deliverable task (skills + API calls + scripting): dsh 3 min vs Claude Code 17 min. "The harness just works so much more efficiently."
2. **Harness shapes epistemics with identical models.** Same research skill, same model: Claude Code output = 5,000 words, 26 sources, more scientific, more conservative with claims; dsh = 4,400 words, 14 load-bearing sources, more relatable/practical, **sometimes too confident** (he caught a claim he disagreed with). He'd hand the Claude Code deliverable to a client, not the dsh one. Confidence calibration lives in the harness, not the model.
3. **Skills are harness-interpreted.** The same skill file produces different behavior per harness and per model — "when you upgrade your model or switch harnesses, skills are interpreted a little bit different every time." Skills need per-harness tuning/verification.

## Design features worth stealing for GKH

4. **Explicit modes with different prompt-mass budgets.** Standard = full agent (file editing, shell, web search, context injection of AGENTS.md/CLAUDE.md + system prompt + skill catalog). Minimal = 2-tool coding agent with persistent bash, NO context injection — "fast, feels cheap, feels efficient" for one-off tasks. PTC mode = parallel/multi-chain tasks. Creator mode = build plugins/presets/UI from inside the harness. Direct support for GKH's per-mode prompt-mass discipline (our measured 3,446 tokens/turn problem) and the user's no-huge-JSON-blob principle.
5. **Trajectory view.** Granular per-step intermediate display in one place + downloadable session log, explicitly used for "turn this session into a skill / build a plugin to fix what just happened." External confirmation of our FR1 transcript persistence + future TUI direction — and the session→skill mining loop GKH's mutator could run.
6. **Everything-is-a-plugin composability** including the agent loop itself and the web search provider — settings-level swappable. (Already in our dsh architecture read; user confirms it's the real draw.)

## Failure reports (external confirmation of our pain points)

7. **Compaction bugs + context regressions in long sessions** — "sometimes it just feels like it completely forgot what I was talking about." The same post-compaction amnesia class our FR4 mandate targets — this is a cross-harness disease, and a working fix is a differentiator.
8. **Developer-preview instability**: random stops, a mouse-lock incident, mode-switch UI bug requiring restart. Not our problem class (we're CLI-first), but a caution for the future TUI.
9. **Plugin supply-chain risk** (his warning): arbitrary plugins from the internet need review before install — GKH's QA-teeth + banned-pattern scans on mutator-synthesized plugins are the right native answer.

## The economic quote (validates the efficiency receipt thesis)

10. "Token prices can be deceiving — it's about **efficiency and cost to completion** rather than cost for tokens. A free/cheap model in an inefficient harness, or a bad model running inefficiently, is not actually cheap." = our `tokens_per_kept_mutation` metric, independently arrived at.

## Verdicts he reached (calibration, not gospel — one user, one week)

- Not a Claude Code replacement for deep work; strong for cheap-model bulk knowledge work/research.
- Customization "in a different league" — but only matters if you actually have harness pain.
- Blind (non-vision) models fail UI/design verification loops regardless of harness — model capability awareness is a routing concern (matches our 9-verb router taxonomy).
