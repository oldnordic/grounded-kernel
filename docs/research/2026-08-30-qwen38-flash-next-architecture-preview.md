# Qwen3.8-Flash-Next Architecture Preview — Distillation

**Source:** Gnana Prasath, "Qwen3.8-Flash-Next: The Architecture Preview That
Makes Qwen4 Interesting", Aug 2026. Tech report:
github.com/QwenLM/Qwen3.8-Flash-Next/blob/main/tech_report.pdf
**Saved:** 2026-08-30. We run this model on strix (UD-IQ3_XXS, llama.cpp
qwen4exp, verified alive 2026-08-30: 72.8 t/s prefill, 17.2 t/s decode).

## What it is

125B-param multimodal MoE + ~51B n-gram embedding tables, ~6B active params
per token. A working preview of the Qwen4 architecture, not Qwen4 itself.
262K context native, 1M with YaRN.

## The four architectural ideas

1. **Hybrid attention stack**: 3 Gated DeltaNet (GDN) recurrent layers : 1
   Qwen Sparse Attention (QSA) layer, repeating. GDN = efficient recurrent
   state carry; QSA = lightweight indexer selects regions, then attention
   over selected micro-blocks.
2. **N-gram embedding tables** (~51B stored params): phrase-level pattern
   memory — memory spent to save repeated computation.
3. **Expanded gated residual connections**: multiple controllable residual
   paths, learned write-backs — reduces interference between attention/expert
   routing/modules.
4. **Multi-token prediction (MTP) modules**: propose several future tokens
   from one hidden state; gains depend on acceptance rates + kernels.

## Vendor numbers (flagged as such)

Trained at ~1/9 the cost of Qwen3.7-Plus; up to 8.6× prefill throughput at
1M tokens *under a 90% cache-hit condition* (favorable repeated-context
serving, not general). Benchmarks: 58.7 DeepSWE, 62.5 SWE-bench Pro, 73.9
CoWorkBench, 84.5 AndroidWorld, 95.7 MathVision CoT.

## Why 17 t/s decode on the Halo makes sense now

~6B active params/token + 3-bit quant = the bandwidth math works on UMA.
The "125B model at 17 tok/s" headline is really "6B-active MoE with 82GB of
resident capacity" — the sparse-compute/dense-storage trade the article warns
about. Storage is what the Halo's 121GB buys; compute sparsity is what the
speed comes from.

## Mappings to our stack (kimi)

- **GDN layers**: the same Gated DeltaNet family as the memoria Qwen3.5 GDN
  work (the memoria-grounded-coding skill's whole debugging protocol:
  ssm_a sign, f32 recurrence, 16≠32 head asymmetry, conv1d cache).
  If llama-rs ever ports qwen4exp, the GDN lessons transfer directly.
- **QSA (indexer → micro-block attention)**: same family as pathseeker's
  select-then-attend — sparse retrieval over the sequence before spending
  attention. Our pathseeker/dflash2 cascade is the inference-time analog.
- **MTP modules**: the training-time version of our speculation cascade
  (dflash2 drafts; MTP bakes drafting into the model).
- **N-gram tables**: phrase-level stored memory ≈ BitReuse's "shared patterns
  stored once" thesis, at embedding scale.

## Caveats

Vendor-reported benchmarks and efficiency claims; "6B active" is a compute
figure, not a memory figure (deployment still needs the full 125B+51B pool
resident or offloaded); engine/quant toolchain maturity is early (qwen4exp
support is PR-fresh in llama.cpp).
