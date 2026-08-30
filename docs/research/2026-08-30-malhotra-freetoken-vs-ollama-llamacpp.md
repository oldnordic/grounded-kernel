# Distillation: "FreeToken Just Shipped — vs Ollama and llama.cpp" (Abhinandan Malhotra, 2026-08-28)

Source: Medium, 7-min read. Benchmarks FreeToken (new edge-native MoE serving engine, arXiv:2608.16157, github.com/FlashML-org/FreeToken) against Ollama and llama.cpp on an RTX 3050 6GB laptop, gpt-oss-20b MXFP4, 3 prompts × 4 runs, median, same harness script for all three.

## The mechanism (the part that matters)

Two design philosophies for idle MoE experts:

- **llama.cpp/Ollama: fixed split at load time.** Layers divided GPU/CPU once; boundary never moves; zero runtime machinery. Ollama auto-picks the split (71% CPU / 29% GPU observed); llama.cpp makes you choose (`-ngl`), and choosing badly costs you.
- **FreeToken: no committed split.** All experts live in CPU RAM as source of truth; spare VRAM becomes a shared **LRU cache of recently-used experts**. On a cache miss, a **bandwidth-adaptive policy** decides on the spot: fetch weights over PCIe OR compute on CPU, based on measured live bandwidth.

## Results (20B model, 6GB VRAM)

FreeToken lost everything: slower generation on all 3 prompts, TTFT 1.17s vs Ollama 0.38s / llama.cpp 0.5s (~3×).

Author's honest reading: the loss is **overhead with nothing to buy back at this size**. Cache-check/evict/bandwidth-measure machinery runs continuously; a 20B model's experts don't churn fast enough for dynamic caching to pay. The 1.17s TTFT is the same overhead surfacing as startup latency.

The 753B-on-one-GPU headline was untestable on this hardware — FreeToken's own app marked 35B and 27B "Insufficient RAM" on 24GB. The paper's stated target is agent workloads with shifting execution patterns on workstation GPUs — exactly the regime this laptop can't reach.

## Mapping to our stack — direct hit on llama-rs

This is our neighborhood. llama-rs already runs the expert-residency game on both our machines:

- **Strix (121GB UMA)**: full expert pinning — 30,720/30,720 experts resident, zero PCIe question because UMA has no PCIe. FreeToken's fetch-vs-compute dilemma literally does not exist on unified memory; that's the AMD-specialization thesis in one sentence.
- **Desktop (7900 XT 20GB + CPU RAM)**: Qwen3.6-35B at 50 t/s with inactive experts offloaded to CPU — the same problem FreeToken solves, but our split is currently dumber (static/zerocopy over PCIe, known bottleneck; the fastpath flag exists precisely because Strix doesn't need it).

What FreeToken has that we don't: **per-miss adaptive decision from measured bandwidth** and **LRU expert cache with usage-driven eviction**. What we have that it doesn't: real hardware where the question matters, plus Pathseeker/dflash2 sitting on top of the same memory hierarchy.

Testable hypothesis for the 125B-on-desktop question: if expert-churn rate × miss cost > adaptivity overhead, a FreeToken-style LRU+adaptive policy beats our static offload on the 7900 XT. On Strix, pinning wins by construction (no bus). The article's negative result at 20B/6GB is the control case, not a refutation.

## Caveats

- Single machine, single model, 3 prompts, 4 runs. Directional, not definitive.
- Windows-only test (WSL failed for FreeToken; Memory Integrity broke llama.cpp DLLs). No Linux numbers.
- FreeToken is days old; the paper's own target regime was untested here — both the hype and the dismissal are premature.
