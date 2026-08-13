# Grounded Kernel Harness (GKH) - Pre-Registration Evaluation Specification

This document is the pre-registered evaluation specification for the Grounded Kernel Harness (GKH). It must be committed before any evaluation runs, and the resulting evaluation must be strictly graded against the criteria defined here.

## 1. Goal and Hypothesis

The primary differentiator of GKH is that it raises **realized task success** on frozen model weights, measured exclusively on **held-out tasks** that the harness never saw during development. The hypothesis is an uplift in realized success through harness discipline (provenance, token budgets, verified loops), not a change in the model's intrinsic capability. 

Prior literature such as HarnessX (arXiv 2606.14249) reported +14.5% average and +44% maximum improvements, but these were measured on the *same* task sets used for evolution, lacking held-out generalization. "Stop Comparing LLM Agents Without Disclosing the Harness" (arXiv 2605.23950) showed a harness-only delta of roughly 10 percentage points (45.9% SEAL vs 55.4% Claude Code on SWE-bench Pro) on the same model and benchmark. 

GKH focuses on demonstrating measurable success rate and honesty improvements over a raw agent baseline on held-out tasks.

## 2. Design

The evaluation compares two conditions using the same frozen model (Kimi API configured via `GKH_LLM_BASE_URL`, `GKH_LLM_API_KEY`, and `GKH_LLM_MODEL` environment variables) executing the same tasks.

*   **RAW Condition**: The model operates a minimal generic loop using only shell and file tools. It lacks GKH verbs, provenance tracking, resource budgets, and the verdict ledger.
*   **GKH Condition**: The model drives the `run_agent_loop` function from `src/grounded_kernel/driver.py` (`run_agent_loop(k, task_statement: str, max_turns: int = 10, max_tokens: int = 1024, session_id: str = "default_session", reviewer=None, feedback_budget: int = 2000)`), utilizing the full GKH verb surface, receipt mechanics, and verification gates.

## 3. Task Set

The evaluation uses exactly 20 real software-engineering tasks drawn from local private repositories: `memoria`, `grounded-kernel`, and `llama-rs` (added by amendment 2026-08-14: the two original repos yielded only 6 mechanically-verified tasks; llama-rs is verified private and has a long test-backed history; `rocmforge` was excluded as public).

*(Amendment 2026-08-14b: the mechanical pipeline over all three repos exhausted at **18 verified tasks** (12 llama-rs, 6 memoria, 0 grounded-kernel — grounded-kernel's commits all exceeded the recorded 400-line filter or lacked separable test ground truth). The sealed set is therefore 10 evolution / 8 held-out. The held-out n=8 on which the §6 verdict bars are defined is preserved; the evolution set carries 10 instead of 12. Two recorded limitations of the sealed set: (i) six tasks are homogeneous `test_from_loader_*` loader commits — the honest output of no-discretion chronological selection; (ii) three llama-rs tasks require `--features hip,opt-gemv` and a free GPU at verify time, so the eval runner must schedule GPU-free windows for them.)*

**Reasoning:** Using local private repositories minimizes the risk of task contamination in the model's pre-training data, providing a more accurate measure of generalization.

**Task Selection Protocol (mechanical, reproducible):**
*   **Source Repositories:** `memoria`, `grounded-kernel`, and `llama-rs` (all verified private via `gh repo view --json isPrivate` on 2026-08-14: llama-rs `isPrivate:true`; the model cannot have seen these tasks in pre-training). `atheneum` is EXCLUDED: it is a public repo, so tasks drawn from its history are contamination-suspect. `rocmforge` was considered and EXCLUDED on the same grounds (verified `isPrivate:false`, 2026-08-14). If any repo's privacy status changes or is asserted otherwise, that assertion must be re-verified before the task list is sealed.
*   **Selection Rule (deterministic):** enumerate candidate commits by a mechanical git query per repo (e.g. `git log --oneline --grep=<bug|fix|feat> --after=<date>` with the exact query recorded in the sealed task JSON), take matches in chronological order, no curator discretion. The exact queries, dates, and filters are part of the sealed task JSON so a third party can reproduce the identical set.
*   **Inclusion Criteria:**
    *   The task must have a mechanically checkable ground truth. This is defined as a test suite or command that deterministically fails on the "before" state and passes on the "after" state, or an outcome that can be strictly diff-verified against the historical patch.
*   **Exclusion Criteria:** 
    *   Tasks requiring external non-mockable web APIs.
    *   Tasks requiring subjective visual or architectural reviews.

## 4. Split and Sealing

The 20 tasks will be split into an **Evolution Set** and a **Held-Out Set**.

*   **Split Ratio:** 12 tasks for the Evolution Set, 8 tasks for the Held-Out Set.
*   **Justification:** A 12/8 split provides enough variance in the evolution set to develop and tune the harness (and serve as its future regression suite), while reserving a substantial enough held-out set to detect large effect sizes in the final scoring run without overfitting.
*   **Sealing Mechanism:** Prior to any evaluation run, the list of all 20 tasks (including their split assignments, initial state commit hashes, and ground truth verification commands) will be compiled into a JSON file. The SHA-256 hash of this JSON file will be committed to the repository in this specification document as the cryptographic seal. The held-out set will remain completely un-executed and un-inspected during harness development.

**SEAL (committed 2026-08-14):** `data/sealed_tasks/tasks.json` — SHA-256 `0cc34444ceb0e3878729cdaf61fb63784a6b0e8db3a46dfcfaac58f45e8fd003`. 18 tasks (10 evolution / 8 held-out per the 2026-08-14b amendment), mechanical selection queries and split rule recorded inside the JSON; fail-before/pass-after evidence in `data/sealed_tasks/verification_log.md`; pipeline in `data/sealed_tasks/generate_tasks.py`.

## 5. Metrics

The evaluation will record the following metrics, ordered by priority:

1.  **Task Success Rate (Primary):** Pass/fail status determined strictly by the mechanical ground truth criteria defined in the task set.
2.  **Wrong-Claim Rate:** The fraction of factual claims in the agent's final report that are not backed by a recorded artifact from that run.
    *   *Claim-Extraction Rule:* A claim is defined as any sentence asserting that a specific code change was made, a test passed, a command ran, or a file exists.
    *   *Backing Rule (symmetric):* A claim counts as backed if it cites an artifact present in that condition's recorded run artifacts — command receipts for GKH, the full recorded shell transcript for RAW. The RAW condition MUST record its complete transcript (every command + output), otherwise this metric is rigged by construction in GKH's favor and the eval is invalid.
    *   *Blinding limitation (acknowledged):* perfect blinding is impossible — GKH reports contain receipts by construction and are structurally identifiable. Mitigation: claim extraction and backing adjudication follow the mechanical rules above only; the scorer applies the rule to the text, not their impression of which condition produced it.
3.  **Tokens-to-Correct:** Total token consumption for successful tasks, extracted directly from the LLM API usage fields.
4.  **Wall-Time-to-Correct:** Total execution time in seconds for successful tasks, derived from invocation timestamps.
5.  **Cost Note:** The total API spend (in USD) will be calculated and reported for both the RAW and GKH conditions across the entire run.

## 6. Statistics and Verdict Bars

The evaluation employs a paired per-task comparison (RAW vs. GKH on the same 20 tasks). The verdict reads the **held-out set only (n=8)**; the evolution set (n=12) is development-visible and its results are reported for context, but cannot contribute to the verdict (the harness may be tuned against it).

*   **Minimum Detectable Effect (honest):** at n=8, each task is 12.5 percentage points. The verdict can only resolve large effects: a 2-task difference (25pp) is the smallest readable signal. A 5–12% swing will not resolve. This is a coarse instrument by design; a PASS here justifies a larger follow-up, it does not establish a precise effect size.

**Whole-Eval Verdict Bars (held-out set, n=8):**
*   **PASS:** GKH succeeds on >= 2 more held-out tasks than RAW (>= 25pp), *and* GKH demonstrates a lower Wrong-Claim Rate.
*   **FAIL:** GKH succeeds on fewer held-out tasks than RAW, or GKH increases the Wrong-Claim Rate without improving Task Success Rate.
*   **INCONCLUSIVE:** any other outcome (0–1 task difference, or mixed metric directions).

*(Note: There is no "promising" verdict. The harness must conclusively prove its utility or fail.)*

## 7. Pre-Registered Failure Pivots

Based on the evaluation outcome, the following next actions are pre-registered:

*   **(a) GKH wins on success but not on tokens:** Proceed with the GKH architecture, but prioritize immediate engineering efforts on token optimization, cache economics, and budget enforcement tuning.
*   **(b) GKH wins on wrong-claims only:** The harness enforces honesty but fails to increase capability. Pivot to expanding the verb surface (e.g., better planning/navigation verbs) or auditor feedback quality before attempting to scale.
*   **(c) No measurable difference:** The harness is currently packaging vanity. Park further GKH development and re-evaluate the core assumptions of the agent loop design against the failure traces.
*   **(d) GKH loses:** The harness discipline actively obstructs the model. Audit the execution traces to identify which GKH constraints (e.g., tight budgets, rigid gate ordering) caused the failures, and consider stripping back the harness.

## 8. Anti-Contamination and Honesty Clauses

*   **No tuning on held-out:** The Held-Out set will not be executed, read, or optimized against during harness development.
*   **Seal integrity:** Any code changes to the GKH harness after the task set seal is committed completely invalidates the held-out claim. Such changes, if unavoidable, must be explicitly reported and will demote the run to an exploratory evolution pass.
*   **Evidence requirement:** Every quantitative metric and qualitative claim in the final report must directly cite the verifiable artifact it was drawn from (receipts, logs, API usage records).

## 9. Deliverables

The final evaluation run must produce and commit the following artifacts to the `data/` directory in this repository:
1.  Raw execution transcripts for all tasks across both conditions.
2.  Complete command receipts and provenance logs.
3.  The blinded scoring sheets used for the wrong-claim rate analysis.
4.  The final, conclusive verdict (PASS, FAIL, or INCONCLUSIVE).
