# Track Specification: Kernel Correctness Divergence Gate (Fast-but-Wrong Rejection)

**Track ID:** `gkh_kernel_correctness_divergence_gate`
**Type:** New Feature — Evolution Gate Extension
**Target Repository:** `grounded-kernel`
**Research Source:** User-directed design session, 2026-09-03, following a
real incident found the same day in `llama-rs`: a HIP flash-attention
kernel Q/dst transpose bug compiled clean, ran without crashing, and
produced coherent-looking (but numerically wrong) output for every
multi-token GPU pass — undetected because nothing checked the actual
numbers against a reference, only that the build succeeded and existing
tests passed. See `llama-rs`'s
`conductor/tracks/llamars_hip_flash_attn_multitoken_transpose_and_stale_mask/`
for the full incident writeup, and this repo's own
`~/.gemini/antigravity-cli/plugins/grounded-coding/skills/kernel-verify-mathbrain/SKILL.md`
(built same day, same incident) for the Antigravity-side version of the
same idea.

---

## 1. Overview & Objective

**The gap, confirmed by direct source read** (not assumed):
`src/grounded_kernel/evolution/fitness.py`'s `compute()` method scores
every evolved candidate as
`composite = 0.7 * accuracy + 0.3 * normalized_efficiency`, zeroed only
by an anti-cheat floor (banned patterns / failing tests). **There is no
numeric-correctness signal anywhere in this path.** "Accuracy" is
test-pass-rate. A kernel change that compiles, doesn't crash, and passes
whatever tests happen to exist can score arbitrarily high on speed while
being numerically wrong — exactly the failure mode the `llama-rs`
incident demonstrated for real, the same day this track was written.

**Objective**: add a real, deterministic numeric-divergence check as a
**hard gate** (same enforcement shape as the existing anti-cheat floor —
a zero, not a soft penalty) for any track touching kernel/numeric code,
using Memoria's math-brain (`memoria run --log-hidden-state`, `bench_ht`)
as the actual computation — never an LLM's self-report of "does this look
correct."

## 2. Requirements & Invariants

1. **Track-type classification**: identify what makes a track
   "kernel-type" for gate purposes. Candidate signal: the diff touches
   `*.cpp`/`*.cu`/`*.hip`/`*.cuh` files, or files matching a
   project-configurable kernel-path pattern (different target repos will
   have different layouts — `hip_kernels/` in `llama-rs`, wherever the
   equivalent lives elsewhere). Do not hardcode a single repo's layout;
   make the pattern a per-target-repo config value, defaulting to a
   reasonable glob.
2. **The divergence check itself must be a real, deterministic
   computation, not an LLM judgment call**:
   - Before the candidate's changes: capture a real baseline via
     `memoria run --model <real model> --prompt <real fixed prompt> --log-hidden-state --log-output <baseline path>` (or the target repo's own
     equivalent reference path — `llama-rs`'s CPU fallback served this
     role in the real incident; Memoria's `h_t` capture is the
     general-purpose version).
   - After the candidate's changes: capture the same, same prompt, same
     config, different output path.
   - Compare with a real numeric diff (cosine similarity and/or
     max/mean absolute difference per layer) — `bench_ht` if the
     candidate's target uses Memoria's own graph corpus format, otherwise
     a direct diff script (see the `kernel-verify-mathbrain` skill's own
     honest note: `bench_ht --help` expects a Memoria-specific
     coords/edges corpus, don't force-fit it onto an unrelated target).
3. **Hard gate, not a fitness component**: if divergence exceeds a
   configurable threshold, `composite = 0.0` — identical enforcement to
   the existing anti-cheat floor in `fitness.py`. A fast-and-wrong
   candidate must score identically to a broken-and-slow one. Do not
   average correctness into the composite score as a soft term; that
   would let enough speed gain outweigh a real correctness regression,
   which is precisely the bug being fixed here.
4. **Speed measurement discipline** (separate from the correctness gate,
   but real per this session's own established practice earlier today):
   real wall-clock, same prompt, minimum 3 runs (not 1 — report all 3,
   not just the best), against both the pre-candidate baseline and (where
   available) an external reference engine. Compile time and theoretical
   FLOPS are not acceptable substitutes for a measured number.
5. **No new gate for non-kernel tracks** — this is additive, scoped to
   kernel/numeric-code tracks only. Do not change `fitness.py`'s existing
   behavior for ordinary code tracks (features, bugfixes, refactors
   outside kernel paths).
6. **Fixed real-input battery, not human-curated per kernel**: per the
   design discussion, the input battery is whatever real prompt set
   already flows through `--log-hidden-state` for the target repo/model
   under test — the gate re-uses that, it does not require a human to
   hand-author a new test-input set per kernel change.
7. **Honest partial-coverage reporting**: if a target repo has no CPU (or
   other independent) reference path to diff against, and Memoria's own
   model support doesn't cover the architecture in question (Memoria
   currently supports GGUF Qwen2.5 0.5B/3B/7B only, per its own
   `CLAUDE.md`), the gate must report "correctness NOT independently
   verified" rather than silently passing or silently blocking — this
   is a real, current limitation to surface, not paper over.

## 3. Non-Goals

- Building a new general-purpose divergence-checking library from
  scratch — reuse Memoria's existing `memoria run --log-hidden-state` /
  `bench_ht` and the target repo's own existing reference path (CPU
  fallback, prior committed version) wherever one already exists, per
  the `kernel-verify-mathbrain` skill's protocol.
- Extending Memoria's own model support matrix (still GGUF Qwen2.5
  0.5B/3B/7B only) — if a kernel candidate targets an unsupported
  architecture, this gate honestly reports reduced coverage (requirement
  7), it does not block on Memoria adding new architecture support first.
- Retroactively re-gating already-`COMPLETED` kernel tracks in this or
  any other repo — this applies going forward.

## 4. Open Questions For Implementation
 
 - Exact threshold for "divergence exceeds acceptable" — needs a real
   calibration pass (what does a genuinely-equivalent refactor's real
   divergence look like vs a real regression's) rather than a guessed
   constant. Start conservative, tune from real data once the gate exists.
 - Where exactly in `pipeline.py`'s gate sequence this new check slots in
   relative to the existing anti-cheat floor and test-pass check — read
   the current gate ordering before deciding, don't guess the insertion
   point.
   - **Answer from Phase 1 code read (`pipeline.py:456-472`, `supervisor.py:766-845`, `qa.py:418-469`)**:
     The gate sequence has three critical layers:
     1. In `pipeline.py:verify_fn()` / `supervisor.py:766-845`:
        - Line 766: `gate_violation = diff_touches_gate_files(...)`
        - Line 772: `resolved, tests_passed, total_tests, test_output = verify_fn()`
        - Line 818: `critic_ok, critic_reason = HyperloomHardwareCritic.evaluate_critic(...)`
        - Insertion Point A (Generation Keep/Discard): If candidate touches kernel files, numeric divergence must be evaluated after `verify_fn()` succeeds and before marking the candidate resolved (`supervisor.py:845`). If divergence exceeds threshold, the generation is marked failed/zeroed, identical to `gate_violation` or `critic_ok == False`.
     2. In `qa.py:418-469` (`run_qa_phase`):
        - Insertion Point B (Final QA Gate Certification): Evaluated alongside typed track stage checks (`qa.py:418-454`), before `QAVerdict.PASS` (`qa.py:465-468`). A kernel-touching track must independently pass numeric divergence against the pre-candidate baseline to achieve `QAVerdict.PASS`.
     3. In `evolution/fitness.py:25-80`:
        - `MultiObjectiveFitness.evaluate()` only receives counts/tokens; if wired here, a boolean flag `divergence_passed: bool = True` (or `tests_passed=False` / `banned_patterns_found=1`) zeroes `anti_cheat_passed` and `composite`.
