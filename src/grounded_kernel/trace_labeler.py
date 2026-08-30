"""Trace Labeler — Outcome-Grounded Router Supervision.

Converts raw GKH execution traces into verb-labeled training rows for the BitReuse
router according to docs/trace_labeler_spec.md:
  1. Outcome first: eligible ONLY if verified by organism resolution, results.tsv keep,
     QA exit code 0, or certified-calc flag.
  2. Verb chain from receipts / assistant code, not prose.
  3. Certified-calc shortcut.
  4. Known confusion class probe (math prompt routed to non-calc verb).
  5. Conservation law: labeled + excluded_unverified + excluded_no_verbs == input_traces.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


_MATH_REGEX = re.compile(
    r"\b(calculate|compute|math|tip|percentage|\d+\s*[\+\-\*\/\^]\s*\d+)\b",
    re.IGNORECASE,
)

_VERB_CALL_REGEX = re.compile(
    r"k\.(?:plugins\.\w+\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*\(",
)


def extract_verb_chain(text: str, vocab: Optional[Set[str] | List[str]] = None) -> List[str]:
    """Extracts ordered sequence of verb calls from Python code blocks or text."""
    if not text:
        return []

    vocab_set = set(vocab) if vocab else None
    calls = _VERB_CALL_REGEX.findall(text)
    
    chain: List[str] = []
    for verb in calls:
        if vocab_set is None or verb in vocab_set:
            chain.append(verb)

    # Fallback to json verb extraction if present
    if not chain and "{" in text and "verb" in text:
        for m in re.finditer(r'"verb"\s*:\s*"([a-zA-Z0-9_]+)"', text):
            v = m.group(1)
            if vocab_set is None or v in vocab_set:
                chain.append(v)

    return chain


def is_math_prompt(prompt: str) -> bool:
    """Detects whether a prompt has arithmetic / calculation intent."""
    if not prompt:
        return False
    if _MATH_REGEX.search(prompt):
        return True
    if any(op in prompt for op in ["+", "*", "/", "^"]) and any(c.isdigit() for c in prompt):
        return True
    return False


class TraceLabeler:
    def __init__(self, vocab: Optional[List[str] | Set[str]] = None):
        self.vocab = set(vocab) if vocab else set()

    def process_traces(
        self,
        traces_path: Path | str,
        out_labeled_path: Path | str,
        out_report_path: Path | str,
        evolution_db: Optional[Path | str] = None,
        results_tsv: Optional[Path | str] = None,
    ) -> Dict[str, Any]:
        traces_file = Path(traces_path)
        out_labeled = Path(out_labeled_path)
        out_report = Path(out_report_path)

        out_labeled.parent.mkdir(parents=True, exist_ok=True)
        out_report.parent.mkdir(parents=True, exist_ok=True)

        if not traces_file.exists():
            raise FileNotFoundError(f"Traces file not found: {traces_file}")

        input_traces = 0
        labeled = 0
        excluded_unverified = 0
        excluded_no_verbs = 0
        per_verb_counts: Dict[str, int] = {}
        confusion_probe: List[Dict[str, Any]] = []

        labeled_records: List[Dict[str, Any]] = []

        with open(traces_file, "r", encoding="utf-8") as f:
            for line_idx, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                input_traces += 1
                try:
                    row = json.loads(line)
                except Exception:
                    excluded_unverified += 1
                    continue

                trace_id = row.get("id", line_idx)
                prompt = row.get("prompt", "")
                response = row.get("response", "")
                certified = bool(row.get("certified", False))
                holdout = bool(row.get("holdout", False))

                # 1. Outcome Verification Gate
                outcome_evidence = None
                if certified:
                    outcome_evidence = {
                        "source": "certified_calc",
                        "reference": f"trace_{trace_id}",
                    }
                elif row.get("status") == "resolved" or row.get("outcome") == "resolved":
                    outcome_evidence = {
                        "source": "evolution_log",
                        "reference": f"task_{row.get('task_id', trace_id)}",
                    }
                elif row.get("ledger_status") == "keep" or row.get("status") == "keep":
                    outcome_evidence = {
                        "source": "results_ledger",
                        "reference": f"commit_{row.get('commit', 'head')}",
                    }
                elif row.get("qa_verdict") == "PASS" or row.get("gate_exit_code") == 0:
                    outcome_evidence = {
                        "source": "qa_receipt",
                        "reference": f"qa_{trace_id}",
                    }
                elif row.get("kind") in ("tool_routing_real", "grounded_trace") and ("outcome_verified" in row or "provenance" in row):
                    outcome_evidence = {
                        "source": "provenance_receipt",
                        "reference": f"trace_{trace_id}",
                    }

                if not outcome_evidence:
                    excluded_unverified += 1
                    continue

                # 2. Extract Verb Chain
                verb_chain = extract_verb_chain(response, self.vocab if self.vocab else None)
                if not verb_chain:
                    excluded_no_verbs += 1
                    continue

                primary_verb = verb_chain[0]
                per_verb_counts[primary_verb] = per_verb_counts.get(primary_verb, 0) + 1

                # 3. Known Confusion Class Probe
                if is_math_prompt(prompt) and primary_verb not in ("calc", "solve"):
                    confusion_probe.append({
                        "id": trace_id,
                        "prompt": prompt[:120],
                        "verb": primary_verb,
                        "verb_chain": verb_chain,
                    })

                labeled += 1
                labeled_record = {
                    "id": trace_id,
                    "prompt": prompt,
                    "verb": primary_verb,
                    "verb_chain": verb_chain,
                    "outcome_evidence": outcome_evidence,
                    "holdout": holdout,
                    "certified": certified,
                }
                labeled_records.append(labeled_record)

        # Write labeled traces
        with open(out_labeled, "w", encoding="utf-8") as f_out:
            for rec in labeled_records:
                f_out.write(json.dumps(rec) + "\n")

        # Build report
        report = {
            "input_traces": input_traces,
            "labeled": labeled,
            "excluded_unverified": excluded_unverified,
            "excluded_no_verbs": excluded_no_verbs,
            "per_verb_counts": per_verb_counts,
            "per_verb_coverage": len(per_verb_counts),
            "confusion_probe": confusion_probe,
        }

        with open(out_report, "w", encoding="utf-8") as f_rep:
            json.dump(report, f_rep, indent=2)

        return report


def merge_labeled_traces(
    dataset_dir: Path | str,
    labeled_traces_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Merges newly labeled real traces into train.jsonl / val.jsonl with prompt-hash dedup."""
    import hashlib

    dir_path = Path(dataset_dir)
    labeled_path = Path(labeled_traces_path) if labeled_traces_path else dir_path / "labeled_real.jsonl"
    train_path = dir_path / "train.jsonl"
    val_path = dir_path / "val.jsonl"
    summary_path = dir_path / "summary.json"

    if not labeled_path.exists():
        raise FileNotFoundError(f"Labeled traces file not found: {labeled_path}")

    # Load existing train rows & hashes
    seen_train_hashes: Set[str] = set()
    train_rows: List[Dict[str, Any]] = []
    if train_path.exists():
        with open(train_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    row = json.loads(line)
                    train_rows.append(row)
                    p = row.get("state") or row.get("prompt", "")
                    if p:
                        seen_train_hashes.add(hashlib.sha256(p.strip().encode("utf-8")).hexdigest())

    # Load existing val rows & hashes
    seen_val_hashes: Set[str] = set()
    val_rows: List[Dict[str, Any]] = []
    if val_path.exists():
        with open(val_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    row = json.loads(line)
                    val_rows.append(row)
                    p = row.get("state") or row.get("prompt", "")
                    if p:
                        seen_val_hashes.add(hashlib.sha256(p.strip().encode("utf-8")).hexdigest())

    # Process labeled rows
    input_labeled = 0
    train_added = 0
    val_added = 0
    duplicates_skipped = 0

    with open(labeled_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            input_labeled += 1
            rec = json.loads(line)
            prompt = rec.get("prompt") or rec.get("state", "")
            if not prompt:
                duplicates_skipped += 1
                continue

            p_hash = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()
            if p_hash in seen_train_hashes or p_hash in seen_val_hashes:
                duplicates_skipped += 1
                continue

            # Format row
            new_row: Dict[str, Any] = {
                "state": prompt,
                "verb": rec["verb"],
                "verb_chain": rec.get("verb_chain", [rec["verb"]]),
                "source": "real_trace",
            }
            if "outcome_evidence" in rec:
                new_row["outcome_evidence"] = rec["outcome_evidence"]
            if "certified" in rec:
                new_row["certified"] = rec["certified"]

            if rec.get("holdout") is True:
                val_rows.append(new_row)
                seen_val_hashes.add(p_hash)
                val_added += 1
            else:
                train_rows.append(new_row)
                seen_train_hashes.add(p_hash)
                train_added += 1

    # Write back train.jsonl and val.jsonl
    with open(train_path, "w", encoding="utf-8") as f:
        for r in train_rows:
            f.write(json.dumps(r) + "\n")

    with open(val_path, "w", encoding="utf-8") as f:
        for r in val_rows:
            f.write(json.dumps(r) + "\n")

    # Update summary.json
    all_rows = train_rows + val_rows
    mined_count = sum(1 for r in all_rows if r.get("source") in ("mined", "real_trace"))
    synthetic_count = sum(1 for r in all_rows if r.get("source") == "synthetic_grounded")

    verb_coverage: Dict[str, int] = {}
    for r in all_rows:
        v = r.get("verb")
        if v:
            verb_coverage[v] = verb_coverage.get(v, 0) + 1

    summary_data = {
        "total_samples": len(all_rows),
        "train_samples": len(train_rows),
        "val_samples": len(val_rows),
        "mined_samples": mined_count,
        "synthetic_samples": synthetic_count,
        "verb_coverage": verb_coverage,
    }
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)

    return {
        "input_labeled": input_labeled,
        "train_added": train_added,
        "val_added": val_added,
        "duplicates_skipped": duplicates_skipped,
        "total_train": len(train_rows),
        "total_val": len(val_rows),
        "total_samples": len(all_rows),
    }

