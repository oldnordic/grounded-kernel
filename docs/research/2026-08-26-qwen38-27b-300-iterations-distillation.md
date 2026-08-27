# Research Synthesis: Qwen3.8-27B & 300 Iterations Closed-Loop Evolution

- **Source**: [YouTube (u6i7h4VVTNY)](https://www.youtube.com/watch?v=u6i7h4VVTNY)
- **Title**: I Let Qwen3.8-27B Code 300 Times… It Built This
- **Date**: 2026-08-26
- **Raw Transcript**: [`docs/research/2026-08-26-qwen38-27b-300-iterations-transcript.md`](2026-08-26-qwen38-27b-300-iterations-transcript.md)

---

## 1. Setup & Stack Architecture

- **Model**: Qwen3.8-27B (NF4 quantized, ~20 GB VRAM).
- **Inference Engine**: Ninfa (specialized high-throughput inference server running on Linux / Docker / RTX 5090).
  - Throughput: Sustained 140–164 tok/s (peaking at ~200 tok/s at temp 0.7).
- **Harness**: DeepSeek Harness (DSH) running on Mac, communicating over local Wi-Fi.
- **Execution Mode**: Goal-seeking autonomous loop (`/goal`), executing 300 continuous self-correction and refinement cycles.

---

## 2. Context Compaction in Multi-Iteration Loops

- **The Problem**: Long iterative agent loops quickly saturate 65k–131k context windows if verbose tool outputs and instruction schemas are retained.
- **The DSH Solution**: Compacting prior state into concise structured summaries, resetting active context, and letting the model execute the next evolutionary step with clean attention.

---

## 3. The Artifact: 300-Iteration Emergence

- **Target**: Single-file, standalone 3D interactive Pantheon scene in pure HTML/JS/CSS with **zero external libraries** (4,000 lines of code, ~200 KB).
- **Emergent Features Over 300 Iterations**:
  - **Dynamic Environment**: Time-of-day solar/lunar cycle, dynamic shadow casting, moving cloud shaders, point-light illumination.
  - **Dynamic Weather System**: Rain shader with surface wetness reflections, wind physics affecting trees and particle clouds.
  - **Procedural Geography**: Connected road networks between aligned architecture, mountains, lighthouse, water bodies, and animated crowd particle agents.

---

## 4. Strategic Implications for GKH + llama-rs

1. **Iterative Local Compute vs. One-Shot Frontier Monoliths**:
   - A **2.4T parameter model** generated a basic, static scene in one shot (10 tok/s, 1 hour runtime).
   - **Qwen3.8-27B in a 300-iteration loop** significantly surpassed the 2.4T one-shot output in fidelity, mechanics, and interactive completeness.
2. **Speed as the Enabler of Evolution**:
   - Iterative loops (like GKH `SupervisorMetaAgent` and `/goal` runs) are only viable when token velocities exceed 100+ tok/s. Slower models make 300 iterations prohibitively expensive in human wait time.
3. **Direct Validation of GKH Software Factory**:
   - Validates GKH’s design: tight evolutionary loops, stage-checked mutations, and automated compaction/receipts enable small, local models (27B/35B on Strix Halo or desktop GPU) to outperform massive cloud APIs.
