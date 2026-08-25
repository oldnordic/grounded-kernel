# Grounded Kernel Harness (GKH) — Test Suite Hierarchy & Tiers

The test suite is organized into three distinct verification tiers to prevent regressions, ensure anti-fabrication wiring, and maintain zero-tolerance honesty guarantees.

---

## 1. Unit & Core Regression Tier (`tests/`)
- **Scope**: Core kernel verbs, plugin lifecycle (quarantine, manifests, laziness), AST context packing, evolutionary supervisor, fitness calculators, and CLI parser.
- **Execution Cadence**: Run on every commit and PR verification.
- **Command**:
  ```bash
  .venv/bin/python -m unittest discover -s tests
  ```
- **Standard Baseline**: $\ge 320$ tests passing ($0$ failures, $0$ errors).

---

## 2. Wiring & Anti-Fabrication Tier (`tests/wiring/`)
- **Scope**: Verifies real end-to-end connectivity between harness components (prevents "everything exists but nothing is connected" defects):
  - `test_cli_calls_real_pipeline.py`: Confirms `gkh pipeline` invokes the true `pipeline.py` spine and produces on-disk artifacts.
  - `test_eventbus_delivery.py`: Confirms lifecycle events are actively delivered to registered subscribers.
  - `test_web_plugin_registered.py`: Confirms the `web` plugin resolves through the lazy contract and returns typed `Response` objects.
  - `test_gate_is_frozen.py`: Confirms pipeline rejects candidate mutations attempting to edit verification gates.
- **Execution Cadence**: Run on every commit as a fast subset gate.
- **Command**:
  ```bash
  .venv/bin/python -m unittest discover -s tests/wiring
  ```

---

## 3. Integration & End-to-End Tier (`tests/integration/`)
- **Scope**: Multi-phase factory workflows and realistic cross-component pipelines:
  - `test_pipeline_e2e.py`: Full 4-phase factory flow (`Director` $\to$ `Investigator` $\to$ `Mutator` $\to$ `QA`) against fixture repositories.
  - `test_web_pipeline_e2e.py`: Investigator web research (`search` + `fetch`) embedded directly in pipeline flow.
- **Execution Cadence**: Run per factory phase changes and before releases.
- **Honest Unavailability**: When offline or in network-isolated sandboxes, live network/LLM tests report honest `UNAVAILABLE` rather than failing or fabricating mock successes.
- **Command**:
  ```bash
  .venv/bin/python -m unittest discover -s tests/integration
  ```

---

## 4. Full Verification Gate (All Tiers)
To run the complete suite across all three tiers:
```bash
.venv/bin/python -m unittest discover -s tests > /mnt/Taciboss/scratch/kimi/logs/full_gate_all_tiers.log 2>&1
```
