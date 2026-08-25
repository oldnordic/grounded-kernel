# Distillation: "The 5-Minute Harness Setup: DeepSeek's Coding Agent (dsh)" — Breath of Code (2026-08)

Source: user-supplied article text. dsh = DeepSeek's open-source agent runtime (MIT, dev preview):
plugin-everything kernel (model adapters, tools, sandboxes, even the agent loop), one-command
web UI (npx @deepseek-ai/dsh web), headless one-shot profile, workspace-rooted FS, approval
policy, local-first (refuses 0.0.0.0), model-agnostic via adapter (incl. Ollama/OpenAI-compat).
Plugin kernel formalizes "reversible effects and reactive dependencies" (Peking U + DeepSeek paper).

## Why it matters: the harness wave is now vendor-official
DeepSeek shipping a harness as a first-class product confirms the thesis (Pi/OpenCode,
computer-use series, karpathy autoresearch, this): the wrapper is the product. dsh is the
closest INDUSTRY analog to GKH's shape — plugin contract, local-first, model-agnostic,
headless offload mode.

## Feature comparison vs GKH (as of 2026-08-25)
- Plugin architecture: dsh "everything is a plugin" ~= GKH plugin contract (manifest + VERBS,
  lazy load). GKH goes further: the ReflectiveMutator SYNTHESIZES new plugins under gate review
  (self-growing plugin set) — dsh has no equivalent.
- Reversible effects: dsh formalizes reversibility in the kernel; GKH implements it as
  git-native keep/discard (commit -> verify -> advance / reset --hard + clean). Same goal,
  different mechanism — GKH's is cruder but already proven on two campaigns (4.75x kernel,
  110 clean no-op rollbacks).
- Offload mode: dsh --profile headless "task" ~= gkh run / gkh evolve --forever + gkh status.
  GKH adds: results.tsv ledger, fitness gates, simplicity penalty, NEVER-STOP loop, stop file.
- Session logs: dsh Trajectory view ~= GKH receipts (argv/exit/stdout/sha256) + FTS log store.
  GKH's are tamper-evident and agent-queryable, not just a UI.
- What dsh HAS that GKH lacks: 5-minute zero-config web UI, trajectory browser UX, four preset
  agent modes, pnpm/Node ecosystem polish, formal reversibility paper.
- What GKH HAS that dsh lacks: self-evolution (supervisor/mutator/gate), GCOT mid-stream
  steering with utility-accruing rules, pre-registered bars + fail-first discipline,
  uncertified-math rule + memoria certified oracle, GPU calibration/evolution campaigns,
  dogfood-proven overnight autonomous runs.

## Steal list (for GKH UX, low effort)
1. Single-command local web UI for status/results.tsv/trajectory browsing (gkh web?).
2. Profile presets (headless vs interactive) as first-class CLI profiles.
3. Read the Peking U/DeepSeek kernel paper when public — reversibility formalism may sharpen
   the git-transaction invariants.

## Caveats kept
dsh is dev preview ("THERE WILL BE COMPATIBILITY-BREAKING CHANGES"); community plugins =
untrusted code (VM, no secrets, human confirmation for high-impact ops) — same permission
discipline as the computer-use field manual.
