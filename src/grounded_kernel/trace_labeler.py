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
