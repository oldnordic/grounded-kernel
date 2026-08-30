# Distillation: "A One-Person Software Factory — Part 1" (Roan Brasil Monteiro, 2026-08-22)

Source: Medium, 78-min read. Token-efficient agentic architecture on Claude Code.
Anchored on Anthropic's two posts (Effective Context Engineering; Effective Harnesses for Long-Running Agents).

## Core thesis

Agent cost = bad logistics, not lack of intelligence. Cited measurements:
- Anthropic Tool Search: 77k → 8.7k tokens of tool schemas (−85%), accuracy 49%→74% on Opus 4
- Cloudflare Code Mode (model writes TS instead of consuming MCP schemas): up to −98.7%
- Cursor dynamic context discovery: −46.9%
- Chroma "Context Rot" report: retrieval/use degrades as window fills ("lost in the middle")

## The three cost formulas (the portable part)

1. Fixed content: size × remaining inferences (3k-token CLAUDE.md × 40 rounds = 120k)
2. Avoidable round: one inference × accumulated history at that point (late rounds cost most)
3. Exploration in main window: exploration tokens × remaining rounds (15k × 30 = 450k vs 15k in a subagent + 200-token report)

Prompt caching softens #1 financially but not cognitively — attention dilution is paid in full, cached or not.

## The five leaks

1. **State rediscovery** — every new session re-orients (10–15k tokens, resent every round). Fix: scripted state summary (~250 tokens) + handoff.md.
2. **Rework from vague specs** — ambiguity resolved by random plausible interpretation; each miss = a full session. Fix: Phase 0 decomposition, executable acceptance, explicit Out-of-scope per task.
3. **Wrong model for the task** — tier price gaps are ~10×; routing well ≈ all context optimizations combined. Fix: model_hint frontmatter, cheap-worker/expensive-auditor.
4. **Accumulated dead context** — stale CLAUDE.md lines, unused MCP servers charge rent forever. Fix: admission criterion + monthly audit.
5. **Loop without executable stop criterion** — "until it's good" has two pathologies (early victory / endless refinement). Fix: gates with honest exit codes.

## Architecture pieces (Part 1 scope)

- **CLAUDE.md admission criterion**: only what is (not cheaply discoverable) AND (needed nearly every session). ~300 lines max. Points to state, doesn't contain it.
- **Permissions as economics**: allowlist what mechanical verification covers (build/test/scripts/local git); deny the irreversible/external (push, rm -rf, curl/wget). Calibration test: 0–1 approval interruptions per session.
- **Hooks > prose**: "a rule that can be code should not be prose." Instructions are probabilistic, gates are deterministic. PostToolUse autoformat (silent on success); PreToolUse verify.sh --quick before git commit.
- **Subagents = context quarantine**, not parallelism: exploration → disposable window; decisions → main session.
- **MCP discipline**: per-project enablement, quarterly audit, trust on-demand discovery.

## Phase 0 / initializer agent

First context window gets a different prompt: produce no product code, only the environment:
1. features.md — all requirements atomic, binary [FAILING]/[PASSING], "prefer 120 small over 30 big"
2. docs/tasks/*.md — YAML frontmatter: id, depends_on (technical impossibility only), features, acceptance (executable commands), model_hint, Out of scope section
3. verify.sh — single gate, exit 0 iff build+test+lint, tail-summarized output
4. Skeleton with one trivial green test

**The interrogation is the highest-ROI step**: initializer must ask decomposition-changing questions first. On the example project, 7 questions (~4 min) killed an entire auth subsystem, a reverse-proration billing task, and an XSS ambiguity before they were built. Catalog pattern: questions phrased as decision-with-named-options, focused on boundaries, terminal states, duplication.

Handoff.md discipline: 15–30 lines, only decisions (with why) and lived traps — "what can the next session NOT deduce from the code?" Buffer, not archive.

## Healthy graph geometry

Wide and shallow: layers of independent tasks, few real sync points. Chain graphs serialize everything; flat graphs hide undeclared dependencies (surface as merge conflicts later). Task tied to >5 features = two tasks.

## Measurement protocol

Per-session CSV: tokens to first useful edit (leak-1 signature; old regime 8–15k, new ~250 + task needs), total session tokens, rounds to green. Author's before/after (5 sessions each): 11.2k→1.85k to first edit, ~410k→~92k total, 38→19 rounds, "not what I meant" 2/5→0/5.

## Honest limits (author's own)

- Exploratory work resists Phase 0 (no executable acceptance for "explore X")
- Maintenance discipline is forever (audits, pruning)
- Measurements are one operator's, not science
- Better models erode the scaffolding; the arithmetic, durable state, and gates survive

## Mapping to our stack (what we already have / what's missing)

Already equivalent or better:
- Durable state in versioned files ≈ atheneum graph + message bus (ours is richer: cross-agent, queryable)
- Handoff.md ≈ compaction summary + envoy handoffs
- Hooks>prose ≈ GKH gates, banned-pattern lint, track_campaign_gate.sh with flock
- Executable acceptance ≈ our verify gates + receipt/sha256 discipline
- Subagent quarantine ≈ our agy/125B split (but we lack the "exploration never enters main context" rigor — agy results come back as receipts I re-verify, which is the audit step the article does manually)
- Model routing (leak 3) ≈ our kimi-orchestrates / agy-implements / 125B-local split — we're already doing cheap-worker/expensive-verifier

Genuinely new / worth stealing:
- The three cost formulas as an explicit decision reflex
- Interrogation-before-decomposition as a mandatory initializer step with a domain question catalog
- "Tokens to first useful edit" as a tracked metric per session (we don't measure this)
- features.md binary scoreboard + N:N task↔feature frontmatter (our conductor tracks are coarser)
- Phase 0 for brownfield: survey pass with [VERIFY] markers separating tested fact from inferred behavior
