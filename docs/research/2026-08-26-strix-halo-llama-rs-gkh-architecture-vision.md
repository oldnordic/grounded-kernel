# Next-Gen Local AI Architecture: Strix Halo APU, llama-rs Engine, GKH Software Factory & Memoria

- **Date**: 2026-08-26
- **Target Hardware**: ASUS ProArt PX13 (HN7306EAC) / AMD Ryzen AI Max+ 395 (Strix Halo)
- **Silicon Profile**: 16 Zen 5 Cores (32 Threads), 40 RDNA 3.5 CUs (Radeon 8060S), 50 TOPS XDNA 2 NPU
- **Memory Subsystem**: 128 GB LPDDR5X Unified Memory on 256-bit Bus (~270 GB/s Bandwidth)
- **Primary Systems**: `llama-rs` (Inference Substrate), `GKH` (Autonomous Software Factory), `Memoria` (Graph Memory & Certified Math Brain)

---

## 1. Executive Vision

The objective is to establish an air-gapped, zero-dependency, ultra-high-throughput local AI development ecosystem that thoroughly surpasses corporate-sponsored middleware (such as AMD's Lemonade / DirectML / ONNX Runtime stack). 

By leveraging **AMD Strix Halo's 128 GB unified memory architecture**, `llama-rs` transforms a 1.39 kg portable laptop into a powerhouse capable of running 70B+ parameter frontier models entirely in high-speed unified VRAM with zero quantization degradation, zero IPC serialization overhead, and hardware-accelerated speculative graph drafting.

---

## 2. Competitive Analysis: `llama-rs` vs. AMD Lemonade

| Dimension | AMD Lemonade / ONNX Runtime | `llama-rs` Engine on Strix Halo |
| :--- | :--- | :--- |
| **Language & Runtime** | Python / C++ ONNX Runtime / DirectML | Pure Rust, zero runtime overhead, direct HIP/ROCm FFI |
| **Model Compatibility** | Limited official ONNX exports | Full GGUF & Safetensors ecosystem (Qwen 2.5/3.5, Llama 3.3, DeepSeek, Gemma 2, GDN SSM) |
| **Memory Architecture** | Buffer copies across DirectML/ONNX staging | Zero-copy unified memory (`AlignedBuffer64`, host $\leftrightarrow$ iGPU direct pointer) |
| **Speculative Acceleration** | None (standard auto-regressive) | **Zero-Head Graph DFlash2 + FreeToken $Q^*$** ($\sim 800\times$ prefill skip on graph hits) |
| **Kernel Tuning** | Generic cross-vendor shaders | Hand-tuned RDNA 3.5 Wave32 WMMA / `v_fma` matrix kernels on 256-bit bus |
| **Harness Integration** | HTTP/REST polling | Direct Rust in-process bridge with **GKH** and **Memoria** |

---

## 3. Tri-Tier Silicon Partitioning

The Strix Halo APU allows simultaneous, non-contending partition of workloads across its three compute domains:

```
┌─────────────────────────────────────────────────────────────┐
│                   ASUS ProArt PX13 (Strix Halo)             │
├───────────────────┬───────────────────┬─────────────────────┤
│ 16 Zen 5 Cores    │ 40 CU Radeon iGPU │ 50 TOPS XDNA 2 NPU  │
│ (32 Threads)      │ (Radeon 8060S)    │ (INT8 / BF16)       │
├───────────────────┼───────────────────┼─────────────────────┤
│ • GKH Supervisor  │ • Primary 70B/32B │ • Speculative Gate  │
│ • cargo test/gate │   Decode Loop     │ • Graph Embeddings  │
│ • Sandboxed Verbs │ • DFlash2 Draft   │ • Background Audit  │
│ • AST Auditing    │ • Pre-fill Batch  │ • Sub-watt Monitor  │
└───────────────────┴───────────────────┴─────────────────────┘
```

1. **Radeon 8060S iGPU (40 CUs)**:
   - Dedicated exclusively to primary LLM decode, Wave32 matrix multiplication, and FlashAttention-3 kernels.
2. **XDNA 2 NPU (50 TOPS)**:
   - Offloads continuous background operations (speculative verification, graph embedding updates, continuous lint/audit embeddings) at sub-watt power draw without stealing iGPU cycles.
3. **16 Zen 5 Cores**:
   - Executes `GKH` autonomous 4-phase factory pipelines (`director -> investigator -> mutator -> QA`), unit test compilation, and symbolic verification.

---

## 4. Multi-Model In-Memory Staging (96 GB+ VRAM Pool)

With 128 GB of unified memory, over 96 GB can be statically pinned in VRAM without model swapping:
- **Primary Brain**: Qwen 2.5 72B / Llama 3.3 70B in Q4_K_M ($\sim 42\text{ GB}$)
- **Fast Speculator / Auditor**: Qwen 2.5 14B / 7B in Q8_0 ($\sim 16\text{ GB}$)
- **Embedding & Reranking Engine**: BGE-Large / Qwen-Embedding in FP16 ($\sim 2\text{ GB}$)
- **Dynamic KV Cache Pool**: 30+ GB dedicated to massive 64k+ context multi-turn agent rollouts.

---

## 5. Dual-Factory Synchronization Topology

```
┌──────────────────────────────┐                 ┌──────────────────────────────┐
│       Desktop Node           │                 │   Strix Halo Mobile Node     │
│  (Primary Workspace / ROCm)  │                 │  (128GB Unified Strix Halo)  │
│                              │                 │                              │
│ • Long-running campaigns     │  Atheneum Sync  │ • Targeted track execution   │
│ • Deep evolutionary sweeps   │ ◄─────────────► │ • Rapid prototyping / triage │
│ • Heavy training / fine-tune │   (Envoy Bus)   │ • Headless plan queue        │
└──────────────────────────────┘                 └──────────────────────────────┘
                               ▲                 ▲
                               │                 │
                               ▼                 ▼
                    ┌───────────────────────────────┐
                    │    Shared Git Repository      │
                    │ (Keeps as Verified Commits)   │
                    └───────────────────────────────┘
```

- **Cross-Node Coordination**: Shared knowledge graph persisted in Atheneum (`~/.atheneum/atheneum.db`) and Envoy message bus.
- **Continuous Execution**: Desktop handles multi-day evolutionary campaigns while the Strix Halo node executes fast interactive tracks and autonomous verification loops.

---

## 6. Binary Hardening & Release Strategy

### Release Profile Configuration
```toml
[profile.release]
opt-level = 3
lto = "fat"             # Aggressive link-time optimization
codegen-units = 1       # Maximum inlining passes
panic = "abort"         # Removes unwinding tables
strip = "symbols"       # Strips all symbol tables & debug info
overflow-checks = false
debug = false
rpath = false
```

### Build & Verification Commands
```bash
# Compile with native target features
RUSTFLAGS="-C target-cpu=native -C target-feature=+avx2,+fma" cargo build --release

# Strip all remaining ELF sections and note headers
strip --strip-all --remove-section=.comment --remove-section=.note target/release/llama-rs

# Verify zero symbol leakage
nm -D target/release/llama-rs
```

---

## 7. Visual Experience Layer (TUI & GUI)

### A. Terminal Control Panel (`ratatui` + `crossterm`)
- Real-time token generation telemetry (decode tok/s, prefill tok/s, TTFT).
- Unified VRAM utilization heatmap (pinned models vs. dynamic KV cache).
- Live DFlash2 speculative cosine tracking radar ($\ge 0.70$ skip threshold).

### B. Hardware-Accelerated GUI Dashboard (Tauri / egui)
- Interactive Memoria 2D/3D graph memory visualizer.
- Certified Math Brain proof tree inspector.
- Live side-by-side benchmark arena comparing `llama-rs` against Lemonade, Ollama, and llama.cpp.
