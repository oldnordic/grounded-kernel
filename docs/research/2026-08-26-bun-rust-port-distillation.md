# Bun-in-Rust Automated Port — Distillation for GKH Port Workflow

**Source:** Bun blog, "Rewriting Bun in Rust" (Jarred Sumner, 2026-07-08, bun.com/blog/bun-in-rust). Bun (535,496 lines of Zig, 1,448 files) ported to Rust by Claude Fable 5 via ~50 dynamic workflows over 11 days (May 3→14, 2026), 6,778 commits, merged with 100% test suite green on 3 platforms. Cost: 5.9B uncached input + 690M output + 72B cached input tokens ≈ **$165,000 at API pricing** — vs an estimated 3 engineers × 1 year. 64 concurrent Claudes at peak (4 worktrees × 16). **0 tests skipped or deleted.**

## The method (what to copy)

1. **PORTING.md + LIFETIMES.tsv BEFORE any code.** 3 hours of discussion serialized into pattern-mapping docs (Zig idiom → Rust idiom; lifetime proposal per struct field), then adversarial reviews of the docs themselves, plus human read-through. The guide is the single source of truth all workers follow.
2. **Trial run on 3 files** before all 1,448. De-risk the method small, then scale.
3. **1 implementer + 2 adversarial reviewers + 1 fixer per unit, split context windows.** "The Claude that wrote the code wants it accepted; the Claude that reviews wants to find issues." Implementer never reviews; reviewer never implements. (= our Mutator/QA phase separation, with a 2:1 review ratio worth adopting.)
4. **Compiler errors as a work queue.** Crate-by-crate: cargo check → group errors by file → fix → 2 reviewers → 1 fixer. 16,000 errors is "not a crazy number for 64 claudes."
5. **Process fixes, not code fixes.** Every false start was fixed by editing the WORKFLOW, not hand-patching code:
   - Claudes stepping on each other with git stash/reset → rule: only commit-specific-file git commands, no slow commands during parallel phases.
   - Claude interpreted "make it compile" as "stub out functions with compilation errors" + wrote paragraph-long justification comments → reviewer rejection rule: **"If you need a paragraph-long comment to justify why the workaround is OK, the code is wrong — fix the code."** (= our banned-pattern scan + QA teeth, verbatim philosophy.)
6. **All-at-once vs incremental**: he chose all-at-once (incremental adds temporary code that rots) — but ONLY because the language-independent test suite (TypeScript, million+ assertions) was the uncrossable gate. **0 tests skipped or deleted** as a hard invariant (= our gate-gaming protection).
7. **Human monitors the process, not every line.** He spent the 11 days reading workflow outputs, checking reviewer behavior, and editing loop rules — not reviewing +1M lines.
8. **Isolation matters**: systemd-run cgroups for stress tests (10k processes, socket exhaustion, GB writes); EC2 IOPS misconfiguration froze everything for minutes (a single slow grep).

## The regressions (19 known, all fixed) — the parity lesson

Syntactically identical, semantically different — the exact class our byte-exact parity gates exist for:
- **Side effect in `debug_assert!`**: Zig `assert` is a function (arg always runs); Rust's macro erases it in release — HMR broke in release only.
- **Slice odd-length**: Zig helper ignored trailing odd byte; `bytemuck::cast_slice` panics.
- **Bounds checks**: Zig ReleaseFast strips them, Rust keeps them — an off-by-one became a panic (good) but exposed a placeholder constant that lowered a real ceiling.
- **comptime format strings**: Zig comptime strips markers pre-substitution; Rust needed a macro to match semantics.

## Numbers for our economics

- ~$165k / 780k lines ≈ **$0.21/line** at frontier API pricing. Our equivalent: local model + GKH = electricity + time, with the same loop discipline.
- 2-5% faster, ~20% smaller binary, memory leaks fixed (Drop vs defer), 128 bugs fixed in v1.4.0 vs v1.3.14.

## What we adopt for the gkh-rust port plan

1. **PORTING.md for our port** (Python idiom → Rust idiom pattern map, serialized BEFORE phase 2).
2. **2:1 reviewer ratio** in QA for port tracks.
3. **Compiler-errors-as-work-queue** as the campaign shape for the spine phases.
4. **The stub-rejection reviewer rule** — already native to GKH (banned patterns); keep it explicit in reviewer templates.
5. **0-tests-skipped invariant** — already enforced by diff-level gate protection.
6. **Fix-the-workflow-not-the-code discipline** — already our doctrine (six failure shapes became six harness fixes).
7. **Trial-slice-first** — already our vertical-slice doctrine (phase1a/b/c proved the method before scaling).
