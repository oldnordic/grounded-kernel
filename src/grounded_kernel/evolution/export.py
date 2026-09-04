"""Campaign Data Curation & Training-Corpus Export (Phase 6 / Req 7).

Curates candidate mutation records from the organisms evolutionary SQLite DB
and results.tsv ledger into durable, versioned JSONL training data.
Negative and rejected candidates are preserved as training signal for router models.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

SCHEMA_VERSION = "v1"


@dataclass
class GateVerdicts:
    anti_cheat_passed: bool = True
    divergence_passed: bool = True
    divergence_reason: Optional[str] = None
    reviewer_passed: bool = True
    reviewer_reason: Optional[str] = None


@dataclass
class CandidateTelemetry:
    tokens_used: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    recall_calls: int = 0
    recall_tokens_injected: int = 0
    driver_recall_calls: int = 0
    model_recall_calls: int = 0
    recall_empty_calls: int = 0
    driver_recall_empty_calls: int = 0
    model_recall_empty_calls: int = 0
    mandates_injected: int = 0
    amnesia_steers: int = 0
    tool_mode: str = "codeblock"
    route_telemetry: Optional[Dict[str, Any]] = None
    gcot_interventions: Optional[List[Dict[str, Any]]] = None


@dataclass
class CandidateTrainingRecord:
    schema_version: str = SCHEMA_VERSION
    record_id: str = ""
    campaign_id: str = ""
    iteration: int = 1
    parent_id: Optional[str] = None
    task_description: str = ""
    target_files: List[str] = field(default_factory=list)
    reproduction_code: str = ""
    patch_diff: str = ""
    test_output: str = ""
    fitness: float = 0.0
    status: str = ""
    outcome: str = "discard"  # "keep" or "discard"
    terminal_campaign_status: str = ""
    gates: GateVerdicts = field(default_factory=GateVerdicts)
    telemetry: CandidateTelemetry = field(default_factory=CandidateTelemetry)
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def get_default_training_corpus_dir(schema_version: str = SCHEMA_VERSION) -> Path:
    """Returns ~/.gkh/training-corpus/<schema_version>/ path."""
    return Path.home() / ".gkh" / "training-corpus" / schema_version


def parse_results_tsv(tsv_path: Union[str, Path]) -> List[Dict[str, str]]:
    """Parse results.tsv into a list of row dicts."""
    p = Path(tsv_path)
    if not p.exists():
        return []
    rows = []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f, delimiter="\t")
            header = next(reader, None)
            for row in reader:
                if len(row) >= 3:
                    rows.append({
                        "commit": row[0].strip(),
                        "score": row[1].strip(),
                        "status": row[2].strip().lower(),
                        "complexity_delta": row[3].strip() if len(row) > 3 else "0",
                        "description": row[4].strip() if len(row) > 4 else "",
                    })
    except Exception:
        pass
    return rows


def _extract_gate_verdicts(test_output: str, status: str, fitness: float) -> GateVerdicts:
    """Extract deterministic gate verdicts from test_output and candidate status."""
    raw_output = test_output or ""

    # Divergence gate
    divergence_passed = True
    divergence_reason = None
    if "NUMERIC DIVERGENCE GATE REJECTION:" in raw_output:
        divergence_passed = False
        match = re.search(r"NUMERIC DIVERGENCE GATE REJECTION:\s*(.*)", raw_output)
        if match:
            divergence_reason = match.group(1).strip()
        else:
            divergence_reason = "Numeric divergence exceeded maximum threshold"

    # Reviewer gate
    reviewer_passed = True
    reviewer_reason = None
    if "BLIND REVIEWER GATE REJECTION:" in raw_output:
        reviewer_passed = False
        match = re.search(r"BLIND REVIEWER GATE REJECTION:\s*(.*)", raw_output)
        if match:
            reviewer_reason = match.group(1).strip()
        else:
            reviewer_reason = "Discrepancy detected between claim and verified artifacts"

    # Anti-cheat floor
    anti_cheat_passed = True
    if "GATE VIOLATION:" in raw_output or raw_output.startswith("GATE VIOLATION"):
        anti_cheat_passed = False
    elif not divergence_passed or not reviewer_passed:
        anti_cheat_passed = False
    elif status == "failed" and fitness <= 0.0 and "REJECTED BY ANTI-CHEAT FLOOR" in raw_output:
        anti_cheat_passed = False

    return GateVerdicts(
        anti_cheat_passed=anti_cheat_passed,
        divergence_passed=divergence_passed,
        divergence_reason=divergence_reason,
        reviewer_passed=reviewer_passed,
        reviewer_reason=reviewer_reason,
    )


def extract_candidate_records(
    campaign_id: str,
    db_path: Optional[Union[str, Path]] = None,
    tsv_path: Optional[Union[str, Path]] = None,
    terminal_status: str = "UNKNOWN",
) -> List[CandidateTrainingRecord]:
    """Extract candidate mutation records for a campaign from organisms DB + results.tsv."""
    if db_path:
        db_p = Path(db_path)
    else:
        local_db = Path.cwd() / "evolution_log.db"
        ath_db = Path.home() / ".atheneum" / "evolution_log.db"
        db_p = local_db if local_db.exists() else ath_db

    if tsv_path:
        tsv_p = Path(tsv_path)
    else:
        tsv_p = Path.cwd() / "results.tsv"

    tsv_rows = parse_results_tsv(tsv_p) if tsv_p.exists() else []

    records: List[CandidateTrainingRecord] = []
    if not db_p.exists():
        return records

    try:
        with closing(sqlite3.connect(db_p)) as conn:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(organisms)")
            cols = [r[1] for r in cur.fetchall()]
            if not cols:
                return records

            col_map = {name: idx for idx, name in enumerate(cols)}

            query = "SELECT * FROM organisms WHERE task_id = ? OR task_id LIKE ? ORDER BY iteration ASC, created_at ASC"
            rows = cur.execute(query, (campaign_id, f"{campaign_id}%")).fetchall()

            for seq_idx, r in enumerate(rows):
                def _get(col_name: str, default: Any = None) -> Any:
                    idx = col_map.get(col_name)
                    if idx is not None and idx < len(r):
                        val = r[idx]
                        return val if val is not None else default
                    return default

                rec_id = str(_get("id") or "")
                parent_id = _get("parent_id")
                task_id_col = str(_get("task_id") or campaign_id)
                raw_iter = int(_get("iteration", 1) or 1)
                iter_match = re.search(r"_iter_(\d+)", task_id_col)
                if iter_match:
                    iteration = int(iter_match.group(1))
                elif raw_iter > 1:
                    iteration = raw_iter
                else:
                    iteration = seq_idx + 1

                strategy_summary = str(_get("strategy_summary") or "")
                raw_target_files = _get("target_files")
                target_files = []
                if raw_target_files:
                    try:
                        loaded = json.loads(raw_target_files) if isinstance(raw_target_files, str) else raw_target_files
                        if isinstance(loaded, list):
                            target_files = [str(x) for x in loaded]
                    except Exception:
                        target_files = [str(raw_target_files)]

                reproduction_code = str(_get("reproduction_code") or "")
                patch_diff = str(_get("patch_diff") or "")
                test_output = str(_get("test_output") or "")
                fitness = float(_get("fitness", 0.0) or 0.0)
                status = str(_get("status") or "").lower()
                created_at = str(_get("created_at") or "")

                gates = _extract_gate_verdicts(test_output, status, fitness)

                # Determine outcome ("keep" or "discard")
                outcome = "discard"
                if status == "resolved":
                    outcome = "keep"
                else:
                    for trow in tsv_rows:
                        desc = trow.get("description", "")
                        if f"Gen {iteration}:" in desc or f"Iteration {iteration} " in desc:
                            if trow.get("status") == "keep":
                                outcome = "keep"
                            break

                # Telemetry
                raw_route = _get("route_telemetry")
                route_dict = None
                if raw_route:
                    try:
                        route_dict = json.loads(raw_route) if isinstance(raw_route, str) else raw_route
                    except Exception:
                        pass

                raw_gcot = _get("gcot_interventions")
                gcot_list = None
                if raw_gcot:
                    try:
                        gcot_list = json.loads(raw_gcot) if isinstance(raw_gcot, str) else raw_gcot
                    except Exception:
                        pass

                telemetry = CandidateTelemetry(
                    tokens_used=int(_get("tokens_used", 0) or 0),
                    prompt_tokens=int(_get("prompt_tokens", 0) or 0),
                    completion_tokens=int(_get("completion_tokens", 0) or 0),
                    recall_calls=int(_get("recall_calls", 0) or 0),
                    recall_tokens_injected=int(_get("recall_tokens_injected", 0) or 0),
                    driver_recall_calls=int(_get("driver_recall_calls", 0) or 0),
                    model_recall_calls=int(_get("model_recall_calls", 0) or 0),
                    recall_empty_calls=int(_get("recall_empty_calls", 0) or 0),
                    driver_recall_empty_calls=int(_get("driver_recall_empty_calls", 0) or 0),
                    model_recall_empty_calls=int(_get("model_recall_empty_calls", 0) or 0),
                    mandates_injected=int(_get("mandates_injected", 0) or 0),
                    amnesia_steers=int(_get("amnesia_steers", 0) or 0),
                    tool_mode=str(_get("tool_mode", "codeblock") or "codeblock"),
                    route_telemetry=route_dict,
                    gcot_interventions=gcot_list,
                )

                record = CandidateTrainingRecord(
                    schema_version=SCHEMA_VERSION,
                    record_id=rec_id,
                    campaign_id=campaign_id,
                    iteration=iteration,
                    parent_id=str(parent_id) if parent_id else None,
                    task_description=strategy_summary,
                    target_files=target_files,
                    reproduction_code=reproduction_code,
                    patch_diff=patch_diff,
                    test_output=test_output,
                    fitness=fitness,
                    status=status,
                    outcome=outcome,
                    terminal_campaign_status=terminal_status,
                    gates=gates,
                    telemetry=telemetry,
                    created_at=created_at,
                )
                records.append(record)
    except Exception as e:
        print(f"⚠️ [EXPORT] Failed to extract records for campaign {campaign_id}: {e}")

    return records


def export_campaign_training_data(
    campaign_id: str,
    output_dir: Optional[Union[str, Path]] = None,
    db_path: Optional[Union[str, Path]] = None,
    tsv_path: Optional[Union[str, Path]] = None,
    terminal_status: str = "UNKNOWN",
    schema_version: str = SCHEMA_VERSION,
) -> Optional[Path]:
    """Export all candidate records for a completed campaign into versioned JSONL.
    
    Returns the path to the exported .jsonl file, or None if no records could be exported.
    """
    records = extract_candidate_records(
        campaign_id=campaign_id,
        db_path=db_path,
        tsv_path=tsv_path,
        terminal_status=terminal_status,
    )

    if not records:
        return None

    if output_dir:
        out_base = Path(output_dir)
    else:
        out_base = get_default_training_corpus_dir(schema_version)

    out_base.mkdir(parents=True, exist_ok=True)
    out_file = out_base / f"{campaign_id}.jsonl"

    try:
        with open(out_file, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
        print(f"📦 [EXPORT] Curated {len(records)} candidates to training corpus: {out_file}")
        return out_file
    except Exception as e:
        print(f"⚠️ [EXPORT] Failed to write training corpus file {out_file}: {e}")
        return None
