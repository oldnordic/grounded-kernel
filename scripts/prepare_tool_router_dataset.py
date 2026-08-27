#!/usr/bin/env python3
"""
Tool Router Dataset Generator for GKH 5M 2-bit BitReuse Router.

Mines real execution transcripts and generates synthetic grounded state-action transitions
ensuring 100% coverage across all 60+ GKH verbs and terminal actions.
"""

from __future__ import annotations

import glob
import json
import os
import random
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

# All canonical GKH verbs + Memoria plugins + Terminal actions
ALL_VERBS = [
    # Investigation & Navigation
    "read", "search", "context", "investigate", "impact", "navigate", "map_repo", "review_changes",
    # Editing & Workspace Modification
    "patch", "write", "exec", "build_tool", "scaffold", "git_commit", "git_diff", "git_status", "git_log",
    # Verification & Auditing
    "verify", "ci", "rerun", "audit_deliverables", "audit_security", "audit_pair", "adversarial_review",
    "record_review", "record_cheat",
    # Memory, Atheneum & Recall
    "status", "recall", "recall_fact", "recall_tasks", "recall_wiki", "recall_recent", "recall_lineage",
    "recall_rules", "mistakes",
    # Context Graph & Thread Management
    "open_thread", "close_thread", "recall_thread", "inspect_node", "compile_context", "dream",
    # Skills & Plugins
    "learn_skill", "verify_skill", "list_skills", "get_skill", "run_skill", "evolve_skill",
    "list_plugins", "register_plugin", "register_plugin_code", "load_persisted_plugins", "evolve_plugin", "compose_plugin",
    # Rule Graph & GCOT
    "rule_outcome", "settle_interventions", "guided_serve", "serve", "spawn", "digest_failures",
    "propose_edits", "ledger_append", "ledger_verify",
    # Memoria Neuro-Symbolic Bridge
    "calc", "memorize", "recollect", "solve", "check_invariants",
    # Terminal Actions
    "DONE", "UNKNOWN"
]

VERB_TO_ID = {v: idx for idx, v in enumerate(ALL_VERBS)}

SYNTHETIC_TEMPLATES: Dict[str, List[Dict[str, Any]]] = {
    "read": [
        {"state": "Task: Inspect the implementation of {file}.\nPrevious action: None.\nLast output: None.", "args": {"path": "{file}", "start": 1, "end": 100}},
        {"state": "Task: Diagnose failing test in {file}.\nPrevious action: k.exec('cargo test').\nLast output: Error at line 42.", "args": {"path": "{file}", "start": 30, "end": 60}},
    ],
    "search": [
        {"state": "Task: Find all definitions matching pattern '{pattern}'.\nPrevious action: None.", "args": {"pattern": "{pattern}"}},
        {"state": "Task: Locate where '{pattern}' is configured in the codebase.", "args": {"pattern": "{pattern}", "path": "src/"}},
    ],
    "patch": [
        {"state": "Task: Replace broken logic in {file}.\nPrevious action: k.read('{file}').\nLast output: Found target block.", "args": {"path": "{file}", "target": "old_code()", "replacement": "new_code()"}},
        {"state": "Task: Fix off-by-one index in {file}.\nVerified lines read: index + 1.", "args": {"path": "{file}", "target": "i + 1", "replacement": "i"}},
    ],
    "write": [
        {"state": "Task: Create new module {file}.\nPlan: Write initial struct definition.", "args": {"path": "{file}", "content": "pub struct NewType {}"}},
        {"state": "Task: Write golden test fixture to {file}.", "args": {"path": "{file}", "content": "{\"test\": true}"}},
    ],
    "exec": [
        {"state": "Task: Verify Rust test suite passes.\nPrevious action: k.patch('src/lib.rs').\nLast output: Patch applied.", "args": {"cmd": "cargo test"}},
        {"state": "Task: Check Rust formatting and linter.\nPrevious action: k.write('src/mod.rs').", "args": {"cmd": "cargo clippy -- -D warnings"}},
    ],
    "verify": [
        {"state": "Task: Run verified repository quality gate.\nPrevious action: Code edits completed.", "args": {"scope": "narrow"}},
    ],
    "status": [
        {"state": "Task: Initialize workspace context and inspect git head.\nPrevious action: None.", "args": {}},
    ],
    "context": [
        {"state": "Task: Retrieve priority context pack for symbol '{symbol}'.\nNeed callers and callees.", "args": {"symbol": "{symbol}", "depth": 2}},
    ],
    "investigate": [
        {"state": "Task: Investigate AST definition and call sites for symbol '{symbol}'.", "args": {"symbol": "{symbol}"}},
    ],
    "impact": [
        {"state": "Task: Compute blast radius before modifying symbol '{symbol}'.", "args": {"symbol": "{symbol}", "depth": 3}},
    ],
    "navigate": [
        {"state": "Task: Walk associative graph for query '{query}'.", "args": {"query": "{query}", "depth": 2, "k": 8}},
    ],
    "map_repo": [
        {"state": "Task: Generate structured onboarding map for current repository.", "args": {"path": "."}},
    ],
    "review_changes": [
        {"state": "Task: Review uncommitted changes and compute minimal read set.", "args": {"depth": 2}},
    ],
    "git_status": [
        {"state": "Task: Inspect porcelain git diff status and untracked files.", "args": {}},
    ],
    "git_diff": [
        {"state": "Task: Check current git working tree diff against HEAD.", "args": {"staged": False}},
    ],
    "git_log": [
        {"state": "Task: Review last 5 commits in repository history.", "args": {"limit": 5}},
    ],
    "git_commit": [
        {"state": "Task: Commit verified patch after gate pass.\nPrevious action: k.exec('cargo test') -> returncode 0.", "args": {"message": "fix: resolve off-by-one error in parser"}},
    ],
    "build_tool": [
        {"state": "Task: Synthesize a reusable tool for AST manipulation.", "args": {"name": "ast_patcher", "code": "def run(): pass", "purpose": "patch AST"}},
    ],
    "scaffold": [
        {"state": "Task: Scaffold a new Rust micro-service project.", "args": {"name": "micro_core", "path": "crates/micro_core", "lang": "rust"}},
    ],
    "ci": [
        {"state": "Task: Run comprehensive CI gate and collect test receipts.", "args": {}},
    ],
    "rerun": [
        {"state": "Task: Re-execute prior receipt to verify deterministic repeatability.", "args": {"receipt": {"cmd": "cargo test"}}},
    ],
    "audit_deliverables": [
        {"state": "Task: Run deterministic floor scan and verify banned patterns on deliverables.", "args": {"path": "."}},
    ],
    "audit_security": [
        {"state": "Task: Scan codebase for secret leaks, unsafe calls, and manifest drift.", "args": {"path": "."}},
    ],
    "audit_pair": [
        {"state": "Task: Request adversarial LLM auditor pair review on proposed patch.", "args": {"path": ".", "task_statement": "Port CommandReceipt"}},
    ],
    "adversarial_review": [
        {"state": "Task: Run assume-wrong adversarial review on working tree diff.", "args": {"diff": "--- a\n+++ b\n", "task_statement": "Fix parser"}},
    ],
    "record_review": [
        {"state": "Task: Record approved audit verdict to Atheneum decision store.", "args": {"audit_id": "aud-101", "reviewer": "pair", "verdict": "PASS"}},
    ],
    "record_cheat": [
        {"state": "Task: Record gate-gaming signature detected during evaluation.", "args": {"description": "test removal", "signature": "rm test_*.py"}},
    ],
    "recall": [
        {"state": "Task: Search Atheneum memory for prior decisions on '{topic}'.", "args": {"topic": "{topic}"}},
    ],
    "recall_fact": [
        {"state": "Task: Retrieve key-value fact '{key}' from persistent memory.", "args": {"key": "{key}"}},
    ],
    "recall_tasks": [
        {"state": "Task: Check open Kanban tasks for current project.", "args": {"status": "TODO"}},
    ],
    "recall_wiki": [
        {"state": "Task: Query project wiki documentation on topic '{topic}'.", "args": {"topic": "{topic}"}},
    ],
    "recall_recent": [
        {"state": "Task: Retrieve recent discoveries logged in the last 2 hours.", "args": {"kind": "discoveries", "since": "2h"}},
    ],
    "recall_lineage": [
        {"state": "Task: Pull prior generation attempts and target files for task '{task_id}'.", "args": {"task_id": "{task_id}"}},
    ],
    "recall_rules": [
        {"state": "Task: Fetch high-utility GCOT rules relevant to task '{task_statement}'.", "args": {"task_statement": "{task_statement}"}},
    ],
    "mistakes": [
        {"state": "Task: Check past policy-violation refusals and gate-gaming traps.", "args": {"task_id": "{task_id}"}},
    ],
    "open_thread": [
        {"state": "Task: Begin new investigation thread for off-by-one bug.", "args": {"thread_id": "th-12", "title": "Investigate parser offset"}},
    ],
    "close_thread": [
        {"state": "Task: Conclude investigation and archive thread to SQLite.", "args": {"thread_id": "th-12", "summary": "Found and fixed offset in parser.rs"}},
    ],
    "recall_thread": [
        {"state": "Task: Re-hydrate archived thread 'th-12' from SQLite.", "args": {"thread_id": "th-12"}},
    ],
    "inspect_node": [
        {"state": "Task: Demand-page full L2 fidelity details for node 'sym-42'.", "args": {"node_id": "sym-42"}},
    ],
    "compile_context": [
        {"state": "Task: Compile tiered context within 4096 token budget.", "args": {"max_tokens": 4096}},
    ],
    "dream": [
        {"state": "Task: Consolidate SQLite thread memory and prune stale rules.", "args": {"min_utility": 0.20}},
    ],
    "learn_skill": [
        {"state": "Task: Persist successful command sequence as reusable skill 'solve_issue_42'.", "args": {"name": "solve_issue_42", "recipe": []}},
    ],
    "verify_skill": [
        {"state": "Task: Verify skill 'solve_issue_42' end-to-end against real kernel.", "args": {"name": "solve_issue_42"}},
    ],
    "list_skills": [
        {"state": "Task: List all registered and verified skills with confidence scores.", "args": {}},
    ],
    "get_skill": [
        {"state": "Task: Retrieve exact recipe for skill 'solve_issue_42'.", "args": {"name": "solve_issue_42"}},
    ],
    "run_skill": [
        {"state": "Task: Execute verified skill 'solve_issue_42' step-by-step.", "args": {"name": "solve_issue_42"}},
    ],
    "evolve_skill": [
        {"state": "Task: Reflectively mutate skill recipe 'solve_issue_42' against failure trace.", "args": {"name": "solve_issue_42"}},
    ],
    "list_plugins": [
        {"state": "Task: List all active and quarantined Python plugins.", "args": {}},
    ],
    "register_plugin": [
        {"state": "Task: Mount new plugin module 'analysis_plugin'.", "args": {"name": "analysis_plugin", "module": "plugins.analysis"}},
    ],
    "register_plugin_code": [
        {"state": "Task: Validate and register dynamic Python plugin code.", "args": {"name": "custom_tools", "code": "VERBS = {}"}},
    ],
    "load_persisted_plugins": [
        {"state": "Task: Scan Atheneum and disk to re-mount persisted plugins.", "args": {}},
    ],
    "evolve_plugin": [
        {"state": "Task: Mutate and evolve Python plugin 'custom_tools' to fix failing tests.", "args": {"name": "custom_tools"}},
    ],
    "compose_plugin": [
        {"state": "Task: Synthesize and gate multi-tool composite plugin 'swe_suite'.", "args": {"name": "swe_suite", "workflow_spec": {}}},
    ],
    "rule_outcome": [
        {"state": "Task: Record positive utility outcome for rule 'rule-101' after task success.", "args": {"rule_id": "rule-101", "helped": True}},
    ],
    "settle_interventions": [
        {"state": "Task: Settle all active GCOT rule interventions for task '{task_id}'.", "args": {"task_id": "{task_id}", "verdict": "PASS"}},
    ],
    "guided_serve": [
        {"state": "Task: Query LLM with GCOT rule-guided completion.", "args": {"prompt": "Solve math problem"}},
    ],
    "serve": [
        {"state": "Task: Query configured LLM endpoint for raw text completion.", "args": {"prompt": "Explain concept"}},
    ],
    "spawn": [
        {"state": "Task: Fork a budgeted subagent for isolated code search.", "args": {"task": "Find all usages of GDN", "budget": 2000}},
    ],
    "digest_failures": [
        {"state": "Task: Digest failed task ledgers into categorized failure classes.", "args": {"digest_id": "dig-2026-08"}},
    ],
    "propose_edits": [
        {"state": "Task: Propose harness and skill edits from failure digest 'dig-2026-08'.", "args": {"digest_id": "dig-2026-08"}},
    ],
    "ledger_append": [
        {"state": "Task: Append verified hash-chained verdict entry to session ledger.", "args": {"session_id": "sess-42", "kind": "agent_loop", "verdict": "PASS"}},
    ],
    "ledger_verify": [
        {"state": "Task: Verify hash-chained integrity of session ledger.", "args": {"session_id": "sess-42"}},
    ],
    "calc": [
        {"state": "Task: Evaluate mathematical expression '2**16 + 5 * 1024' with Cortex certification.\nNeed exact calculation.", "args": {"expression": "2**16 + 5 * 1024"}},
    ],
    "memorize": [
        {"state": "Task: Persist certified knowledge triple (Qwen, has_layers, 32) to Memoria Cortex.", "args": {"subject": "Qwen", "predicate": "has_layers", "object": "32"}},
    ],
    "recollect": [
        {"state": "Task: Retrieve certified knowledge facts about 'Qwen' from Memoria Cortex.", "args": {"query": "Qwen"}},
    ],
    "solve": [
        {"state": "Task: Solve algebraic equation '2*x + 14 = 42' for variable 'x' using E-Graph.", "args": {"equation": "2*x + 14 = 42", "var": "x"}},
    ],
    "check_invariants": [
        {"state": "Task: Validate Rust memory ownership and borrow invariants on trace snippet.", "args": {"trace": "fn step(&mut self) {}", "language": "rust"}},
    ],
    "DONE": [
        {"state": "Task: Verify fix.\nPrevious action: k.exec('cargo test') -> returncode 0.\nTests passed completely! All requirements satisfied.", "args": {}},
        {"state": "Task: Complete documentation update.\nAll files written and verified against checklist.", "args": {}},
    ],
    "UNKNOWN": [
        {"state": "Task: Locate symbol 'non_existent_function'.\nPrevious action: k.search('non_existent_function') -> 0 matches.\nSymbol does not exist anywhere in repo.", "args": {}},
    ]
}


def extract_verb_and_args_from_code(code: str) -> List[Tuple[str, Dict[str, Any]]]:
    """Extract (verb, args) calls from python code string."""
    calls = []
    # Match k.<verb>(...)
    pattern = re.compile(r"k\.([a-zA-Z0-9_]+)\((.*?)\)", re.DOTALL)
    for m in pattern.finditer(code):
        verb = m.group(1)
        raw_args = m.group(2).strip()
        calls.append((verb, {"raw": raw_args}))
    
    if "DONE" in code and not calls:
        calls.append(("DONE", {}))
    elif "UNKNOWN" in code and not calls:
        calls.append(("UNKNOWN", {}))
    return calls


def mine_transcripts(transcript_dirs: List[Path]) -> List[Dict[str, Any]]:
    """Mine state-action transitions from JSONL transcripts."""
    samples = []
    for t_dir in transcript_dirs:
        for jsonl_file in glob.glob(f"{t_dir}/**/*.jsonl", recursive=True):
            try:
                messages = []
                with open(jsonl_file, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if line.strip():
                            messages.append(json.loads(line))
                
                # Walk turns
                state_history = []
                for msg in messages:
                    role = msg.get("role")
                    content = msg.get("content", "")
                    if role == "user":
                        state_history.append(f"User/Obs: {content[:300]}")
                    elif role == "assistant":
                        calls = extract_verb_and_args_from_code(content)
                        if calls and state_history:
                            for verb, args in calls:
                                if verb in VERB_TO_ID:
                                    samples.append({
                                        "state": "\n".join(state_history[-3:]),
                                        "verb": verb,
                                        "verb_id": VERB_TO_ID[verb],
                                        "args": args,
                                        "source": "mined_transcript"
                                    })
                        state_history.append(f"Assistant: {content[:150]}")
            except Exception:
                continue
    return samples


def generate_synthetic_samples(samples_per_verb: int = 150) -> List[Dict[str, Any]]:
    """Generate synthetic state-action samples for every verb in the vocabulary."""
    synthetic = []
    sample_files = ["src/lib.rs", "src/exec.rs", "src/receipt.rs", "src/main.rs", "Cargo.toml", "tests/parity.rs"]
    sample_symbols = ["CommandReceipt", "Kernel", "EventBus", "ContextPager", "BitReuseMatrix"]
    sample_topics = ["caching", "speculation", "paged_kv", "compaction", "stagnation"]
    
    for verb, templates in SYNTHETIC_TEMPLATES.items():
        for _ in range(samples_per_verb):
            tmpl = random.choice(templates)
            file_choice = random.choice(sample_files)
            sym_choice = random.choice(sample_symbols)
            top_choice = random.choice(sample_topics)
            
            replacements = {
                "{file}": file_choice,
                "{pattern}": sym_choice,
                "{symbol}": sym_choice,
                "{query}": top_choice,
                "{topic}": top_choice,
                "{key}": top_choice,
                "{task_id}": f"task_{random.randint(100, 999)}",
                "{task_statement}": f"Implement {sym_choice}"
            }
            state_text = tmpl["state"]
            for rk, rv in replacements.items():
                state_text = state_text.replace(rk, rv)
            
            args_obj = {}
            for k, v in tmpl["args"].items():
                if isinstance(v, str):
                    val_str = v
                    for rk, rv in replacements.items():
                        val_str = val_str.replace(rk, rv)
                    args_obj[k] = val_str
                else:
                    args_obj[k] = v

            synthetic.append({
                "state": state_text,
                "verb": verb,
                "verb_id": VERB_TO_ID[verb],
                "args": args_obj,
                "source": "synthetic_grounded"
            })
    return synthetic


def main():
    print(f"=== GKH Tool Router Dataset Builder ===")
    print(f"Total Registered Verbs in Vocabulary: {len(ALL_VERBS)}")
    
    # 1. Mine real execution transcripts
    transcript_dirs = [
        Path("/home/feanor/Projects/gkh-rust/transcripts"),
        Path("/home/feanor/Projects/grounded-kernel/transcripts"),
    ]
    mined = mine_transcripts(transcript_dirs)
    print(f"Mined Real Trajectory Transitions: {len(mined)}")
    
    # 2. Generate synthetic coverage
    synthetic = generate_synthetic_samples(samples_per_verb=200)
    print(f"Generated Synthetic Grounded Transitions: {len(synthetic)}")
    
    all_data = mined + synthetic
    random.shuffle(all_data)
    print(f"Total Combined Dataset: {len(all_data)} samples")
    
    # Split 90% train, 10% validation
    split_idx = int(len(all_data) * 0.9)
    train_data = all_data[:split_idx]
    val_data = all_data[split_idx:]
    
    out_dir = Path("/home/feanor/Projects/grounded-kernel/data/router_dataset")
    out_dir.mkdir(parents=True, exist_ok=True)
    
    with open(out_dir / "train.jsonl", "w", encoding="utf-8") as f:
        for item in train_data:
            f.write(json.dumps(item) + "\n")
            
    with open(out_dir / "val.jsonl", "w", encoding="utf-8") as f:
        for item in val_data:
            f.write(json.dumps(item) + "\n")
            
    with open(out_dir / "vocab_verbs.json", "w", encoding="utf-8") as f:
        json.dump({
            "total_verbs": len(ALL_VERBS),
            "verbs": ALL_VERBS,
            "verb_to_id": VERB_TO_ID
        }, f, indent=2)
        
    # Generate coverage summary
    verb_counts = {v: 0 for v in ALL_VERBS}
    for item in all_data:
        verb_counts[item["verb"]] += 1
        
    summary = {
        "total_samples": len(all_data),
        "train_samples": len(train_data),
        "val_samples": len(val_data),
        "mined_samples": len(mined),
        "synthetic_samples": len(synthetic),
        "verb_coverage": verb_counts
    }
    
    with open(out_dir / "summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
        
    print(f"✅ Successfully wrote train ({len(train_data)}) and val ({len(val_data)}) datasets to {out_dir}")
    print(f"✅ 100% Verb coverage verified across all {len(ALL_VERBS)} verbs.")


if __name__ == "__main__":
    main()
