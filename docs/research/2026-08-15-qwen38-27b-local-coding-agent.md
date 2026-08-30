# Qwen 3.8 Is Finally Out — Opus-Level Agentic Coding With Local AI

**Source:** Caspar Bannink, Aug 15, 2026 (Medium). Saved 2026-08-29.
**Model card:** https://huggingface.co/Qwen/Qwen3.8-27B
**Quants:** https://huggingface.co/unsloth/Qwen3.8-27B-GGUF

## Annotation (kimi, 2026-08-29)

Run recipe (verified from deployment guides 2026-08-30): KV cache must be
q8_0 — `--cache-type-k q8_0 --cache-type-v q8_0 --flash-attn on --jinja`,
ctx 32768, batch 2048 / ubatch 512 (modelscope.cn/learn/435959). Purpose-built
NVFP4-MTP-Q8attn GGUF variant exists. Synergy: llama-rs Q8_0 KV FlashAttention
kernels (laptop, gfx1151) match this model's required cache type.
Download: UD-Q4_K_XL (17.9GB) queued to strix ~/Projects/models/Qwen3.8-27B-GGUF.

This article covers **Qwen3.8-27B dense** — NOT the Qwen3.8-Flash-Next
(125B MoE, Qwen4 arch, PLE/ngram layers) downloaded to strix today
(82GB UD-IQ3_XXS). Two different models, both relevant:

- **27B dense (this article):** Q4 = 15.7–17.9 GB weights → fits the
  DESKTOP RX 7900 XT (20GB) at Q4 with careful context, and trivially fits
  strix. Dense arch is likely far closer to what llama-rs already supports
  than Flash-Next's Qwen4/PLE stack. Vendor numbers: 73.0 Terminal-Bench 2.1,
  61.7 SWE-bench Pro (vs Qwen3.6-27B's 63.4/53.5) — the agentic jump is the
  story: planning, tool use, failure recovery.
- **Flash-Next 125B (downloaded):** stronger ceiling, needs arch work
  (agent-7 gap analysis in flight).

Article's honest caveats worth keeping: weights ≠ runtime (KV + buffers +
context), 262K native context is a model limit not a hardware promise, and
the bench numbers are vendor-reported (Claude Code harness, temp 1.0).
Deployment ladder: Q4 on 24GB plausible; Q5 tight; Q6+ no.

---

## Full article text

Qwen 3.8–27B changes the local coding-agent calculation. Weights land
between 15.7GB and 17.9GB, so the RTX 3090/4090 class is a plausible place
to run an open coding model.

Qwen reports 73.0 on Terminal Bench 2.1 and 61.7 on SWE-bench Pro, up from
63.4 and 53.5 for Qwen 3.6–27B (vendor-reported). Comparison rows: Muse
Glimmer-30B 51.7/51.2; Opus4.6 Max 78.2/53.4 — mixed vs Opus (trails TB2.1,
leads SWE-bench Pro), not a knockout.

Official card: 27B dense causal LM with vision encoder, 64 layers,
Apache 2.0, image+video understanding, 262,144-token native context (1M with
YaRN).

Memory reality (three pools people collapse): weights / runtime VRAM (KV,
buffers, drivers, vision) / system RAM or unified memory. Hardware routing
rule from the article: 24GB VRAM = Q4 sweet spot; 16GB = compromise; 32GB+
gives margin for Q5/context/agent overhead.

Context: 262K native is a model limit; usable context depends on quant,
runtime, KV settings, and what else occupies the card. Compact 32K/64K
window + aggressive summarization beats a 262K vanity setting.

Deployment ladder (Unsloth GGUF sizes): IQ4XS 15.7GB, Q4KS 16.1GB,
Q4KM 17.1GB, UD-Q4K_XL 17.9GB; Q5 19.3–20.2GB; Q6 22.9GB; Q8 29GB.

Sane first week: Q4 + bounded coding task + modest context; judge by
completed work (read repo, patch, run command, interpret failure, better
second move), not tok/s screenshots. The proposed honest test: one bounded
feature, one failing test, one small refactor, verify the final diff works.

Source links: Qwen3.8-27B model card; unsloth Qwen3.8-27B-GGUF; Meta Muse
Glimmer-30B card.
