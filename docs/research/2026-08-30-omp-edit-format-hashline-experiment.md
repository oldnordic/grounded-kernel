# Edit-Format Experiment (omp hashline vs content-anchored) — Distillation

**Source:** Chew Loong Nian, "Claude Code's Edit Format Beat omp's Default on
12 of My 15 Fumbled Edits", Aug 2026. Offline controlled experiment on omp
(oh-my-pi), 150 cells, no model in the loop (deterministic appliers).

## The finding

Five edit modes in one agent binary, same file, same edits, one deliberate
anchor slip per cell:

- **Content-anchored** (replace = Claude Code's old_string/new_string;
  patch = unified diff; apply_patch = Codex envelope; sloppy = omp's
  byte-exact markers): **0 wrong writes in 60 bad-anchor cells** — they
  recover (fuzzy match) or refuse, never invent a location.
- **hashline** (omp's default: line number + 4-hex whole-file hash tag, body
  is destination-only, no restated content): **12 of 15 wrong-line writes,
  ALL silent (reported success)**. The tag authenticates the FILE, not the
  LINE; an off-by-one line number is taken on trust. A parse gate (tree-
  sitter boundary repair) caught only the 3 cases where the wrong line was
  load-bearing.
- Faithful anchors: all five modes 15/15, including drifted files (hashline's
  stale-anchor recovery genuinely works).

## The principle (quotable)

"The redundancy the other four formats carry is not waste. It is the
checksum. Delete it to save tokens and you have built a format that cannot
tell a correct edit from a confident one." — i.e., **make the model say
something the engine can disagree with.** A green checkmark from an edit
tool is a claim, not a measurement.

Also notable: omp demotes four model families (Kimi, MiMo, DeepSeek V4
Flash, Step 3.7 Flash) off hashline onto sloppy because they miscount
anchors — capability-based format routing, and the untrusted models get the
format WITH redundancy. (Kimi is on that list; fair.)

## What it means for our stack

- **GKH's k.patch(path, target, replacement) is content-anchored** — the
  correct class. The engine can and does refuse on target mismatch (the
  refuse tests exist in the suite). Never trade that away for token savings;
  if a hashline-style mode is ever added, it needs a content checksum per
  edited span, not just per file.
- **Silent wrong writes are the edit-layer version of our fabricated
  receipts** — same disease: success reported without verification. The
  verification-before-completion rule covers it at the harness layer; the
  edit layer needs it too: patch application must verify the result (re-read
  the span after write) rather than trusting "applied".
- For llama-rs/dsh agents editing code on strix tasks: prefer replace-class
  formats in any tooling we build; a refusal is a free retry, a wrong write
  is a debugging session.

## Caveats

Author-flagged asymmetries: sloppy got a slightly easier fixture, patch/
apply_patch were under-contexted vs their prompts; headline unaffected.
Single 24-line fixture; mechanism-level, not benchmark-grade.
