# Research Synthesis: The Next Wave of AI (Tibo / OpenAI Interview)

- **Source**: [YouTube (4qjEgPojjzM)](https://www.youtube.com/watch?v=4qjEgPojjzM)
- **Speaker**: Tibo (Thibault Sottiaux, OpenAI; formerly DeepMind)
- **Date**: 2026-08-26
- **Raw Transcript**: [`docs/research/2026-08-26-how-to-understand-the-next-wave-of-ai-tibo-interview-transcript.md`](2026-08-26-how-to-understand-the-next-wave-of-ai-tibo-interview-transcript.md)

---

## 1. DeepMind Origins & Product Shipping Friction
- **Pre-ChatGPT Precursors**: DeepMind developed internal conversational models like `LM Chat` ~1 year before ChatGPT.
- **Incumbent Paralysis**: Google/DeepMind struggled to ship due to corporate fear of disrupting cash cows, lack of unified product-research pipelines, and high "stop energy".
- **OpenAI Dynamic**: Bottoms-up autonomy, close research-product co-design, and active willingness to self-disrupt.

---

## 2. Convergence of Coding & Chat into a Single "Personal AGI"
- **Codex & ChatGPT Merge**: Rejecting fragmented tools / persona dropdowns (e.g., "developer mode" vs. "general mode").
- **Spectrum Adaptation**: Engineering, design, and analysis are human abstractions; the underlying harness should be single, multimodal (voice-first), and dynamically adapt to individual user context.
- **Skill File & Subagent Overhead**: Current coding agents suffer from clunky skill-file maintenance and brittle subagent orchestration that break the user illusion. The goal is deep contextual awareness that is proactive and seamless.

---

## 3. The "Laptop as a Bottleneck" & Cloud Agent Scaling
- **Hardware Mismatch**: Personal computers are sized for human physical/cognitive constraints (typing speed, a few open apps). Frontier models can drive 100+ concurrent environments.
- **Shift in Bottlenecks**: At ultra-fast token generation speeds (10x-14x), generation is no longer the bottleneck; CPU execution, tool-call serialization, and network latency dominate.
- **Concurrent Sub-Tasking**: Offloading exploratory spikes, test generation, and verification concurrently to overcome tool-call latency.

---

## 4. Attention Architecture & Cognitive Flow
- **Cognitive Overhead of Asynchronous Agents**: Managing 10-15 parallel agents with 30-45 minute latencies causes severe context-switching fatigue.
- **Synchronous Ultra-Fast Flow**: High token speeds combined with voice allow developers to stay in a tight, synchronous creative loop (instant prototypes in seconds, live canvas steering).
- **Two Distinct System Classes**:
  1. *Personal In-Flow Agent*: Highly tailored, multimodal, interactive assistant.
  2. *Autonomous Background Systems*: Headless automation loops for complex, deterministic maintenance (e.g. continuous log-based perf optimization, automated CVE patching).

---

## 5. Recursive Self-Improvement in the Serving & Infra Stack
- **Beyond Model-Training-Model**: Using frontier models to re-engineer CUDA kernels, optimize inference runtimes, and refactor the critical execution path.
- **Measured Gains**: 80% price reductions (e.g. Luna) and 60% throughput speedups achieved by applying AI to the inference infrastructure.
- **Token Efficiency Compounding**: Efficiency grows both from raw inference throughput (tok/s) and algorithmic token efficiency (fewer tokens required per reasoning step across generations).
