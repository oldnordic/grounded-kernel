# Distillation: "Pi Agent vs OpenCode: Same Qwen 3.8 Model, Completely Different Results" (2026-08-24)

Source: YouTube, Cloud Codes channel, 13:00 — https://www.youtube.com/watch?v=fvIVGmwgk4w
Raw transcript: 2026-08-24-pi-vs-opencode-harness-transcript.txt (same dir).
Relevance: GKH's core premise — the HARNESS is part of the measurement. This video is
independent, source-level evidence for it, plus concrete methodology warnings for the
GKH-vs-OpenCode A/B runs (scripts: /mnt/Taciboss/scratch/kimi/scripts/gkh_qwen36_ab.py,
opencode_qwen36_ab.py).

## The three harness-owned levers (evidence from reading both codebases)

1. COMPACTION TIMING (the forgetting rule)
   - OpenCode (overflow.ts): compact when running total >= context_window - MAX_OUTPUT_TOKENS,
     where MAX_OUTPUT_TOKENS = 32,000 is a CONSTANT ceiling (line 18), not a default.
     On a 100k window: compaction fires at ~68k (user observed 67k — code reproduces it).
   - Pi: compact when context > window - reserve, reserve = flat 16,384 -> 83.6k on same window.
     15.6k more tokens retained. Declaring an input limit caps reserve at 20k (the subreddit
     "fill all three limits" workaround).
   - GKH consequence (load-bearing): against the 64k llama.cpp server window used in our A/B
     runs, OpenCode's rule fires at 64k - 32k = ~32k — HALF the window summarized away early;
     Pi's rule fires at ~47.5k. This is direct external support for context_v2's thesis
     ("64k ctx is an ATTENTION budget, not memory to fill"; size-triggered compaction,
     /mnt/Taciboss/scratch/kimi/briefs/agy_gkh_context_v2.md) and for the autopsy finding
     "opencode wins because it never forgets (0 compactions / 57 steps)" — compaction policy
     alone swings agentic outcomes.

2. SYSTEM PROMPT MASS
   - OpenCode: handwritten per-family prompt files (8 families); Qwen not covered -> falls to
     default.txt = 8,528 chars (~1,400 words), written for a hosted assistant (tells the model
     to fetch OpenCode docs) — handed to a local model.
   - Pi: no prompt file; 1,352-char assembled template (6x smaller); skills = name + one line,
     body loaded only on demand. "Pi is better because it does not do anything extra."
   - GKH consequence: keep the driver's system prompt minimal and measured; prompt mass is a
     variable to REPORT in A/B runs, not a constant to hide.

3. SAMPLER DEFAULTS (the two-line bug)
   - OpenCode transform.ts: `if modelID contains "qwen": temperature=0.55, top_p=1.0` —
     substring match, any provider, silently overriding server/user settings. Qwen's model
     card asks temp 1.0 / top_p 0.95 (thinking). Snuck in 2025-08-02 inside a formatting
     commit ("Ignore fix dev branch"), survived 381 days, fixed by bot PR merged in 9 minutes
     after a reddit post. Both projects now have tests asserting no sampling params are sent
     unless configured (Pi wrote theirs Aug 3; OpenCode Aug 18 — after being caught).
   - GKH consequence (validates shipped work): commit b8604d1ae7 (GKH_DRIVER_TEMPERATURE /
     GKH_LLM_TEMPERATURE env wiring, default unchanged) is exactly the discipline this bug
     violated. REQUIRED A/B HYGIENE: verify the opencode side of our A/B sends NO implicit
     sampling overrides (or pin identical params on BOTH sides explicitly), otherwise the
     comparison measures OpenCode's name-matched bug, not harness design. One grep of the
     opencode request path per run; print resolved sampler settings into every scorecard.

## Methodology warnings for GKH A/B (the part that "proves something important")

- ONE-SHOT COMPARISONS ARE NOISE: SlopCodeBench, DeepSeek V4 Flash on Pi — run A = 1/17
  checkpoints (bottom of table), run B = 5/17 (top). Same model, same harness, same benchmark,
  5x spread. => GKH A/B needs repeated runs and spread reporting; never conclude from N=1.
- LEADERBOARDS RANK PAIRS, NOT MODELS: Terminal-Bench prints agent+model+effort. Gemini 3 Pro:
  73.9% under Terminus-2 vs 65.8% under Google's OWN Gemini CLI (8.1 pts from the wrapper,
  and the model-maker's own harness LOSES). GPT-5.5: 83.1 under Codex vs 78.0 under Terminus-2.
  Wrapper effect 0.2-8.1 pts — LARGER THAN MOST MODEL UPGRADES.
- QWEN'S OWN FOOTNOTE: Alibaba's SWE-bench Pro / NL2Repo / DeepSWE numbers were "evaluated
  with the Claude Code harness" — they ran their own model inside a rival's harness to make
  the numbers credible. Harness choice is part of the result; report GKH results as
  GKH-version + model + sampler + effort quadruples.
- THE VILLAIN IS THE INVISIBLE DEFAULT: "when your model feels dumber this week than last
  week, that is usually why." Every harness makes choices the user didn't agree to and can't
  see. GKH's receipts layer + explicit config is the structural answer — keep it that way.

## Cross-links
- context_v2 design (size-triggered compaction + cold store): briefs/agy_gkh_context_v2.md
- Sampler wiring commit: b8604d1ae7; turn-budget/pager commits: a85f36cde4, 15f12a768c
- DFlash2 distillation (same day, speculative-side evidence): llama-rs/docs/research/
  2026-08-24-dflash2-distillation.md
