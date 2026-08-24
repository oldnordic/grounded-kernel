# Distillation: "Computer Use: The Hardest Harness Problem" — Shrashti Singhal (2026-08, series part 7)

Source: user-supplied article text. OSWorld arc: 14.9% (Oct 2024) -> low 80s verified -> OSWorld 2.0
knocks best agents back to ~20%. Thesis: "the harness is the product; the model provides
judgment, everything else is engineering you own" — our GKH premise verbatim.

## The 5-beat loop and the step everyone skips
Screenshot -> Reason -> Ground -> Act -> VERIFY. Naive loops screenshot before decisions only;
the agent plans against a mental fiction of the screen and compounds divergence. Post-action
verification ("describe what changed on screen" — adversarial, not confirmatory) roughly
doubles screenshot cost but takes 25-step completion from 28% to 78% (95%->99% per-step).
"Verification isn't overhead on the work. Verification is the work."

## Error compounding (the domain's brutal shape)
25 actions x 95%/step = 28% task completion; 99%/step = 78%. Chained irreversible
micro-decisions with zero structured feedback = the hardest harness domain.

## Screenshot-token economics (context engineering in hostile terrain)
~1,200 tokens/screenshot (1280x720); append-only history => 40-step task costs ~1M image
tokens (arithmetic series of re-reads). Fixes: (1) keep last-N (3) screenshots as images,
replace older with text placeholders (placeholder NOT deletion — keeps prompt-cache stable);
(2) resolution discipline: downscale yourself, keep scale factor, zoom-on-demand for detail
("foveation"); (3) text-first when possible: a11y tree/DOM is cheaper than pixels — but
coverage is stark (Agent-E: 95.7% success static site vs 27.3% dynamic JS-heavy); (4) fixed
overhead ~1,200 tokens/system+tool-def per request matters at scale.
=> same principle as our context_v2: context is an ATTENTION BUDGET, spent deliberately.

## Grounding (intent -> coordinates): 4 approaches, industry landed on hybrids
native pixels (universal, click-accuracy varies) / set-of-marks (regression->multiple choice,
pipeline risk) / a11y-DOM (cheap+precise when it works, coverage kills it) / native GUI models
(UI-TARS, end-to-end RL, separate from reasoning model). Rule: structure when you can,
pixels when you must, verify visually either way.

## Permission ladder (blast radius tiers — in the HARNESS, not the prompt)
read-only (silent) / reversible writes (act + log) / hard-to-reverse (explicit human
confirmation showing WHAT will happen) / irreversible-catastrophic (blocked or out-of-band
approval). "Prompts are advice; harnesses are law." Anthropic system card: prompt-injection
hijack rate 31.5% with no safeguards -> 0.5% with full stack (trained resistance + injection
classifiers + confirmation behavior) = 60x reduction from the STACK, not the model.
Plus: sandbox by default (dedicated VM/profile, site allowlists), permission tier in every
trace span, adversarial eval pages (hidden instructions, malicious alt-text).

## Failure-mode field guide (map onto GKH detectors)
- confident misclick (grounding) / stale-world spiral (no post-action screenshot) /
  DOOM LOOP (identical action x N — our GKH REPEATED TOOL CALL INTERVENTION is this detector) /
  token bonfire (screenshots in history forever) / injected agent (page-content goals) /
  FALSE FINISH ("The screen saying 'Success!' is a claim, not a fact" — verify the ARTIFACT:
  file, email, DB row — literally our receipts philosophy) / benchmark mirage (80% OSWorld,
  40% your workflows — build a 20-task eval from real workflows).

## Case-study bets: Anthropic (general model + harness-first scaffolding), OpenAI
(Operator standalone -> folded into ChatGPT agent; cloud-hosted browser = sandbox-by-default),
Google (narrow to browser-only: "shrinking the world raises reliability"),
ByteDance UI-TARS (own the whole stack, data flywheel as moat).

## Where it plugs into our stack
- COMPUTER_USE / LINUX verbs (9-verb router): this article IS the harness spec for that verb —
  5-beat loop with mandatory verify, identical-action cap, permission ladder in code, artifact
  verification, last-N screenshot retention, text-first via a11y (orca computer-use CLI already
  speaks accessibility trees).
- hermes-agent driver: mature base (skills/computer-use, terminal+browser); harden with the
  ladder + injection evals before any real-account use.
- GKH parallels already present: repeated-tool-call intervention (doom loop), receipts layer
  (artifact > pixels), 0-FA discipline (injection resistance), context budgeting (token bonfire).
