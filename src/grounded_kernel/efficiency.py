"""GKH Efficiency Receipt & Token Economics Telemetry (FR2, FR3).

Provides campaign-level token efficiency analysis, recall telemetry reporting,
and server-reported cache pass-through.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Union


def extract_cache_telemetry(usage: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Extracts server-reported cache metrics or returns honest-abstain.
    
    FR3 requirement: Pass-through capture of cache usage if returned by endpoint;
    return {"available": False, "reason": ...} when absent. Never estimate.
    """
    if not usage or not isinstance(usage, dict):
        return {
            "available": False,
            "reason": "No usage data returned by endpoint",
        }

    # Check for known cache fields in OpenAI / Anthropic / Local responses
    cached_tokens = 0
    found_cache_field = False
    details = {}

    if "prompt_tokens_details" in usage and isinstance(usage["prompt_tokens_details"], dict):
        p_details = usage["prompt_tokens_details"]
        if "cached_tokens" in p_details:
            cached_tokens += int(p_details["cached_tokens"] or 0)
            found_cache_field = True
            details["prompt_tokens_details"] = p_details

    for key in ("cache_read_input_tokens", "cache_creation_input_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "cached_tokens"):
        if key in usage:
            found_cache_field = True
            val = int(usage[key] or 0)
            details[key] = val
            if key in ("cache_read_input_tokens", "prompt_cache_hit_tokens", "cached_tokens"):
                cached_tokens = max(cached_tokens, val)

    if found_cache_field:
        return {
            "available": True,
            "cached_tokens": cached_tokens,
            "details": details,
        }

    return {
        "available": False,
        "reason": "No cache usage fields returned by endpoint",
    }


@dataclass
class EfficiencyReceipt:
    """Immutable campaign efficiency receipt."""
    campaign_id: Optional[str] = None
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_generations: int = 0
    gate_passes: int = 0
    keeps: int = 0
    tokens_per_kept_mutation: float = float("inf")
    tokens_per_gate_pass: float = float("inf")
    prompt_mass_per_turn: Optional[float] = 0.0
    recall_calls_total: int = 0
    recall_calls_per_generation: float = 0.0
    recall_tokens_total: int = 0
    recall_tokens_per_generation: float = 0.0
    driver_recall_calls: int = 0
    model_recall_calls: int = 0
    recall_empty_calls: int = 0
    driver_recall_empty_calls: int = 0
    model_recall_empty_calls: int = 0
    auto_recall_injection_rate: float = 0.0
    model_recall_calls_per_generation: float = 0.0
    recall_empty_rate: float = 0.0
    mandates_injected_total: int = 0
    amnesia_steers_total: int = 0
    gcot_interventions_total: int = 0
    gcot_effective_count: int = 0
    gcot_ignored_count: int = 0
    gcot_exhausted_count: int = 0
    gcot_by_detector: Dict[str, Dict[str, int]] = field(default_factory=dict)
    route_calls: Dict[str, int] = field(default_factory=dict)
    route_tokens: Dict[str, int] = field(default_factory=dict)
    route_empty: Dict[str, int] = field(default_factory=dict)
    verb_calls: Dict[str, int] = field(default_factory=dict)
    completion_share: Optional[float] = 0.0
    token_split_available: bool = True
    cache_telemetry: Dict[str, Any] = field(default_factory=lambda: {"available": False, "reason": "No cache usage fields returned by endpoint"})
    tool_mode: str = "codeblock"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "total_tokens": self.total_tokens,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_generations": self.total_generations,
            "gate_passes": self.gate_passes,
            "keeps": self.keeps,
            "tokens_per_kept_mutation": "INF" if self.tokens_per_kept_mutation == float("inf") else self.tokens_per_kept_mutation,
            "tokens_per_gate_pass": "INF" if self.tokens_per_gate_pass == float("inf") else self.tokens_per_gate_pass,
            "prompt_mass_per_turn": self.prompt_mass_per_turn,
            "recall_calls_total": self.recall_calls_total,
            "recall_calls_per_generation": self.recall_calls_per_generation,
            "recall_tokens_total": self.recall_tokens_total,
            "recall_tokens_per_generation": self.recall_tokens_per_generation,
            "driver_recall_calls": self.driver_recall_calls,
            "model_recall_calls": self.model_recall_calls,
            "recall_empty_calls": self.recall_empty_calls,
            "driver_recall_empty_calls": self.driver_recall_empty_calls,
            "model_recall_empty_calls": self.model_recall_empty_calls,
            "auto_recall_injection_rate": self.auto_recall_injection_rate,
            "model_recall_calls_per_generation": self.model_recall_calls_per_generation,
            "recall_empty_rate": self.recall_empty_rate,
            "mandates_injected_total": self.mandates_injected_total,
            "amnesia_steers_total": self.amnesia_steers_total,
            "gcot_interventions_total": self.gcot_interventions_total,
            "gcot_effective_count": self.gcot_effective_count,
            "gcot_ignored_count": self.gcot_ignored_count,
            "gcot_exhausted_count": self.gcot_exhausted_count,
            "gcot_by_detector": self.gcot_by_detector,
            "route_calls": self.route_calls,
            "route_tokens": self.route_tokens,
            "route_empty": self.route_empty,
            "verb_calls": self.verb_calls,
            "completion_share": self.completion_share,
            "token_split_available": self.token_split_available,
            "cache_telemetry": self.cache_telemetry,
            "tool_mode": self.tool_mode,
        }


def compute_efficiency_receipt(
    results_tsv_path: Optional[Union[Path, str]] = None,
    db_path: Optional[Union[Path, str]] = None,
    cwd: Optional[Union[Path, str]] = None,
    campaign_id: Optional[str] = None,
    all_campaigns: bool = False,
) -> EfficiencyReceipt:
    """Computes campaign efficiency metrics from results.tsv and evolutionary SQLite DB."""
    base_dir = Path(cwd) if cwd else Path.cwd()
    
    if db_path:
        db_p = Path(db_path)
    else:
        local_db = base_dir / "evolution_log.db"
        ath_db = Path.home() / ".atheneum" / "evolution_log.db"
        db_p = local_db if local_db.exists() else ath_db

    if results_tsv_path:
        tsv_p = Path(results_tsv_path)
    elif db_path and not cwd:
        tsv_p = db_p.parent / "results.tsv"
    else:
        tsv_p = base_dir / "results.tsv"

    # 1. Parse results.tsv for keeps
    keeps = 0
    if tsv_p.exists():
        try:
            with open(tsv_p, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f, delimiter="\t")
                header = next(reader, None)
                for row in reader:
                    if len(row) >= 3 and row[2].strip().lower() == "keep":
                        keeps += 1
        except Exception:
            pass

    # 2. Query SQLite organisms
    total_tokens = 0
    prompt_tokens = 0
    completion_tokens = 0
    idx_p_tok = -1
    idx_c_tok = -1
    total_generations = 0
    gate_passes = 0
    recall_calls_total = 0
    recall_tokens_total = 0
    driver_recall_calls = 0
    model_recall_calls = 0
    recall_empty_calls = 0
    driver_recall_empty_calls = 0
    model_recall_empty_calls = 0
    mandates_injected_total = 0
    amnesia_steers_total = 0
    gcot_interventions_total = 0
    gcot_effective_count = 0
    gcot_ignored_count = 0
    gcot_exhausted_count = 0
    gcot_by_detector: Dict[str, Dict[str, int]] = {}
    route_calls_acc: Dict[str, int] = {}
    route_tokens_acc: Dict[str, int] = {}
    route_empty_acc: Dict[str, int] = {}
    effective_campaign_id = campaign_id

    if db_p.exists():
        try:
            with closing(sqlite3.connect(db_p)) as conn:
                cur = conn.cursor()
                cur.execute("PRAGMA table_info(organisms)")
                cols = [r[1] for r in cur.fetchall()]
                
                idx_task = cols.index("task_id") if "task_id" in cols else 2
                idx_tokens = cols.index("tokens_used") if "tokens_used" in cols else 13
                idx_status = cols.index("status") if "status" in cols else 11
                idx_repro = cols.index("reproduction_passed") if "reproduction_passed" in cols else 7
                idx_fitness = cols.index("fitness") if "fitness" in cols else 10
                idx_recall_calls = cols.index("recall_calls") if "recall_calls" in cols else -1
                idx_recall_tok = cols.index("recall_tokens_injected") if "recall_tokens_injected" in cols else -1
                idx_p_tok = cols.index("prompt_tokens") if "prompt_tokens" in cols else -1
                idx_c_tok = cols.index("completion_tokens") if "completion_tokens" in cols else -1
                idx_driver_recall = cols.index("driver_recall_calls") if "driver_recall_calls" in cols else -1
                idx_model_recall = cols.index("model_recall_calls") if "model_recall_calls" in cols else -1
                idx_recall_empty = cols.index("recall_empty_calls") if "recall_empty_calls" in cols else -1
                idx_driver_recall_empty = cols.index("driver_recall_empty_calls") if "driver_recall_empty_calls" in cols else -1
                idx_model_recall_empty = cols.index("model_recall_empty_calls") if "model_recall_empty_calls" in cols else -1
                idx_mandates = cols.index("mandates_injected") if "mandates_injected" in cols else -1
                idx_amnesia = cols.index("amnesia_steers") if "amnesia_steers" in cols else -1
                idx_gcot_iv = cols.index("gcot_interventions") if "gcot_interventions" in cols else -1
                idx_route_tel = cols.index("route_telemetry") if "route_telemetry" in cols else -1
                idx_tool_mode = cols.index("tool_mode") if "tool_mode" in cols else -1

                if campaign_id:
                    rows = cur.execute(
                        "SELECT * FROM organisms WHERE task_id = ? OR task_id LIKE ?",
                        (campaign_id, f"{campaign_id}%"),
                    ).fetchall()
                    effective_campaign_id = campaign_id
                elif not all_campaigns:
                    latest_row = cur.execute("SELECT task_id FROM organisms ORDER BY rowid DESC LIMIT 1").fetchone()
                    if latest_row and latest_row[0]:
                        effective_campaign_id = latest_row[0]
                        rows = cur.execute(
                            "SELECT * FROM organisms WHERE task_id = ? OR task_id LIKE ?",
                            (effective_campaign_id, f"{effective_campaign_id}%"),
                        ).fetchall()
                    else:
                        rows = []
                else:
                    rows = cur.execute("SELECT * FROM organisms").fetchall()
                    effective_campaign_id = "ALL"

                total_generations = len(rows)

                for r in rows:
                    t_used = int(r[idx_tokens] or 0) if idx_tokens < len(r) else 0
                    total_tokens += t_used
                    
                    status = str(r[idx_status] or "").lower() if idx_status < len(r) else ""
                    repro_p = bool(r[idx_repro]) if idx_repro < len(r) else False
                    fit = float(r[idx_fitness] or 0.0) if idx_fitness < len(r) else 0.0
                    
                    if status == "resolved" or repro_p or fit >= 1.0:
                        gate_passes += 1

                    if idx_recall_calls >= 0 and idx_recall_calls < len(r):
                        recall_calls_total += int(r[idx_recall_calls] or 0)
                    if idx_recall_tok >= 0 and idx_recall_tok < len(r):
                        recall_tokens_total += int(r[idx_recall_tok] or 0)
                    if idx_p_tok >= 0 and idx_p_tok < len(r):
                        prompt_tokens += int(r[idx_p_tok] or 0)
                    if idx_c_tok >= 0 and idx_c_tok < len(r):
                        completion_tokens += int(r[idx_c_tok] or 0)
                    if idx_driver_recall >= 0 and idx_driver_recall < len(r):
                        driver_recall_calls += int(r[idx_driver_recall] or 0)
                    if idx_model_recall >= 0 and idx_model_recall < len(r):
                        model_recall_calls += int(r[idx_model_recall] or 0)
                    if idx_recall_empty >= 0 and idx_recall_empty < len(r):
                        recall_empty_calls += int(r[idx_recall_empty] or 0)
                    if idx_driver_recall_empty >= 0 and idx_driver_recall_empty < len(r):
                        driver_recall_empty_calls += int(r[idx_driver_recall_empty] or 0)
                    if idx_model_recall_empty >= 0 and idx_model_recall_empty < len(r):
                        model_recall_empty_calls += int(r[idx_model_recall_empty] or 0)
                    if idx_mandates >= 0 and idx_mandates < len(r):
                        mandates_injected_total += int(r[idx_mandates] or 0)
                    if idx_amnesia >= 0 and idx_amnesia < len(r):
                        amnesia_steers_total += int(r[idx_amnesia] or 0)
                    if idx_gcot_iv >= 0 and idx_gcot_iv < len(r) and r[idx_gcot_iv]:
                        try:
                            gcot_data = json.loads(r[idx_gcot_iv]) if isinstance(r[idx_gcot_iv], str) else r[idx_gcot_iv]
                            if isinstance(gcot_data, list):
                                for iv in gcot_data:
                                    if isinstance(iv, dict):
                                        gcot_interventions_total += 1
                                        outc = str(iv.get("outcome", "pending")).lower()
                                        if outc == "effective":
                                            gcot_effective_count += 1
                                        elif outc == "ignored":
                                            gcot_ignored_count += 1
                                        elif outc == "exhausted":
                                            gcot_exhausted_count += 1

                                        det = str(iv.get("detector") or iv.get("detector_name") or "unknown")
                                        if det not in gcot_by_detector:
                                            gcot_by_detector[det] = {"total": 0, "effective": 0, "ignored": 0, "exhausted": 0}
                                        gcot_by_detector[det]["total"] += 1
                                        if outc in gcot_by_detector[det]:
                                            gcot_by_detector[det][outc] += 1
                        except Exception:
                            pass
                    if idx_route_tel >= 0 and idx_route_tel < len(r) and r[idx_route_tel]:
                        try:
                            rt_data = json.loads(r[idx_route_tel])
                            if isinstance(rt_data, dict):
                                for r_name, r_stats in rt_data.items():
                                    if isinstance(r_stats, dict):
                                        route_calls_acc[r_name] = route_calls_acc.get(r_name, 0) + int(r_stats.get("calls", 0))
                                        route_tokens_acc[r_name] = route_tokens_acc.get(r_name, 0) + int(r_stats.get("tokens", 0))
                                        route_empty_acc[r_name] = route_empty_acc.get(r_name, 0) + int(r_stats.get("empty", 0))
                        except Exception:
                            pass
        except Exception:
            pass

    # Per-direction token telemetry is either measured or unavailable.
    # Never estimate a split (house rule, line ~21: "Never estimate").
    token_split_available = idx_p_tok >= 0 and idx_c_tok >= 0

    tokens_per_kept = (total_tokens / keeps) if keeps > 0 else float("inf")
    tokens_per_gate = (total_tokens / gate_passes) if gate_passes > 0 else float("inf")
    if token_split_available:
        completion_share: Optional[float] = (completion_tokens / total_tokens) if total_tokens > 0 else 0.0
        prompt_mass_per_turn: Optional[float] = (prompt_tokens / max(1, total_generations * 5)) if total_generations > 0 else 0.0
    else:
        completion_share = None
        prompt_mass_per_turn = None

    recall_calls_per_gen = (recall_calls_total / max(1, total_generations))
    recall_tokens_per_gen = (recall_tokens_total / max(1, total_generations))

    auto_recall_inj_rate = ((driver_recall_calls - driver_recall_empty_calls) / max(1, driver_recall_calls)) if driver_recall_calls > 0 else 0.0
    model_recall_per_gen = model_recall_calls / max(1, total_generations)
    rec_empty_rate = (recall_empty_calls / max(1, recall_calls_total)) if recall_calls_total > 0 else 0.0

    dominant_tool_mode = "codeblock"
    if idx_tool_mode >= 0 and rows:
        last_val = rows[-1][idx_tool_mode]
        if last_val:
            dominant_tool_mode = str(last_val)

    return EfficiencyReceipt(
        campaign_id=effective_campaign_id,
        total_tokens=total_tokens,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_generations=total_generations,
        gate_passes=gate_passes,
        keeps=keeps,
        tokens_per_kept_mutation=tokens_per_kept,
        tokens_per_gate_pass=tokens_per_gate,
        prompt_mass_per_turn=prompt_mass_per_turn,
        recall_calls_total=recall_calls_total,
        recall_calls_per_generation=recall_calls_per_gen,
        recall_tokens_total=recall_tokens_total,
        recall_tokens_per_generation=recall_tokens_per_gen,
        driver_recall_calls=driver_recall_calls,
        model_recall_calls=model_recall_calls,
        recall_empty_calls=recall_empty_calls,
        driver_recall_empty_calls=driver_recall_empty_calls,
        model_recall_empty_calls=model_recall_empty_calls,
        auto_recall_injection_rate=auto_recall_inj_rate,
        model_recall_calls_per_generation=model_recall_per_gen,
        recall_empty_rate=rec_empty_rate,
        mandates_injected_total=mandates_injected_total,
        amnesia_steers_total=amnesia_steers_total,
        gcot_interventions_total=gcot_interventions_total,
        gcot_effective_count=gcot_effective_count,
        gcot_ignored_count=gcot_ignored_count,
        gcot_exhausted_count=gcot_exhausted_count,
        gcot_by_detector=gcot_by_detector,
        route_calls=route_calls_acc,
        route_tokens=route_tokens_acc,
        route_empty=route_empty_acc,
        verb_calls={},
        completion_share=completion_share,
        token_split_available=token_split_available,
        cache_telemetry={"available": False, "reason": "No cache usage fields returned by endpoint"},
        tool_mode=dominant_tool_mode,
    )

def compute_efficiency_receipt_from_log_records(
    records: list[dict[str, Any]],
    campaign_id: Optional[str] = None,
) -> EfficiencyReceipt:
    """Computes an EfficiencyReceipt directly from a list of generation records/dictionaries."""
    total_tokens = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_generations = len(records)
    gate_passes = 0
    keeps = 0
    recall_calls_total = 0
    recall_tokens_total = 0
    driver_recall_calls = 0
    model_recall_calls = 0
    recall_empty_calls = 0
    driver_recall_empty_calls = 0
    model_recall_empty_calls = 0
    mandates_injected_total = 0
    amnesia_steers_total = 0
    gcot_interventions_total = 0
    gcot_effective_count = 0
    gcot_ignored_count = 0
    gcot_exhausted_count = 0
    gcot_by_detector: Dict[str, Dict[str, int]] = {}
    route_calls_acc: Dict[str, int] = {}
    route_tokens_acc: Dict[str, int] = {}
    route_empty_acc: Dict[str, int] = {}

    for r in records:
        t_used = int(r.get("tokens_used") or r.get("total_tokens") or 0)
        total_tokens += t_used
        prompt_tokens += int(r.get("prompt_tokens") or 0)
        completion_tokens += int(r.get("completion_tokens") or 0)

        status = str(r.get("status") or "").lower()
        repro_p = bool(r.get("reproduction_passed", False))
        gate_p = bool(r.get("gate_passed", False))
        fit = float(r.get("fitness_score") or r.get("fitness") or 0.0)
        if status == "resolved" or repro_p or gate_p or fit >= 1.0:
            gate_passes += 1
        if bool(r.get("keep", False)):
            keeps += 1

        recall_calls_total += int(r.get("recall_calls_total") or r.get("recall_calls") or 0)
        recall_tokens_total += int(r.get("recall_tokens_total") or r.get("recall_tokens_injected") or 0)
        driver_recall_calls += int(r.get("driver_recall_calls") or 0)
        model_recall_calls += int(r.get("model_recall_calls") or 0)
        recall_empty_calls += int(r.get("recall_empty_calls") or 0)
        driver_recall_empty_calls += int(r.get("driver_recall_empty_calls") or 0)
        model_recall_empty_calls += int(r.get("model_recall_empty_calls") or 0)
        mandates_injected_total += int(r.get("mandates_injected") or 0)
        amnesia_steers_total += int(r.get("amnesia_steers") or 0)

        gcot_data = r.get("gcot_interventions", [])
        if isinstance(gcot_data, str):
            try:
                gcot_data = json.loads(gcot_data)
            except Exception:
                gcot_data = []
        if isinstance(gcot_data, list):
            for iv in gcot_data:
                if isinstance(iv, dict):
                    gcot_interventions_total += 1
                    det = iv.get("detector") or iv.get("detector_name") or "unknown"
                    outc = iv.get("outcome") or "pending"
                    if outc == "effective":
                        gcot_effective_count += 1
                    elif outc == "ignored":
                        gcot_ignored_count += 1
                    elif outc == "exhausted":
                        gcot_exhausted_count += 1

                    if det not in gcot_by_detector:
                        gcot_by_detector[det] = {"total": 0, "effective": 0, "ignored": 0, "exhausted": 0}
                    gcot_by_detector[det]["total"] += 1
                    if outc in gcot_by_detector[det]:
                        gcot_by_detector[det][outc] += 1

        rt = r.get("route_telemetry", {})
        if isinstance(rt, str):
            try:
                rt = json.loads(rt)
            except Exception:
                rt = {}
        if isinstance(rt, dict):
            for r_name, r_stats in rt.items():
                if isinstance(r_stats, dict):
                    route_calls_acc[r_name] = route_calls_acc.get(r_name, 0) + int(r_stats.get("calls", 0))
                    route_tokens_acc[r_name] = route_tokens_acc.get(r_name, 0) + int(r_stats.get("tokens", 0))
                    route_empty_acc[r_name] = route_empty_acc.get(r_name, 0) + int(r_stats.get("empty", 0))

    # Per-direction token telemetry is either measured or unavailable.
    # Never estimate a split (house rule: "Never estimate").
    token_split_available = any(
        r.get("prompt_tokens") is not None or r.get("completion_tokens") is not None
        for r in records
    )

    tokens_per_kept = (total_tokens / keeps) if keeps > 0 else float("inf")
    tokens_per_gate = (total_tokens / gate_passes) if gate_passes > 0 else float("inf")
    if token_split_available:
        completion_share: Optional[float] = (completion_tokens / total_tokens) if total_tokens > 0 else 0.0
        prompt_mass_per_turn: Optional[float] = (prompt_tokens / max(1, total_generations * 5)) if total_generations > 0 else 0.0
    else:
        completion_share = None
        prompt_mass_per_turn = None

    recall_calls_per_gen = (recall_calls_total / max(1, total_generations))
    recall_tokens_per_gen = (recall_tokens_total / max(1, total_generations))

    auto_recall_inj_rate = ((driver_recall_calls - driver_recall_empty_calls) / max(1, driver_recall_calls)) if driver_recall_calls > 0 else 0.0
    model_recall_per_gen = model_recall_calls / max(1, total_generations)
    rec_empty_rate = (recall_empty_calls / max(1, recall_calls_total)) if recall_calls_total > 0 else 0.0

    dominant_tool_mode = "codeblock"
    if records:
        dominant_tool_mode = records[-1].get("tool_mode") or "codeblock"

    return EfficiencyReceipt(
        campaign_id=campaign_id,
        total_tokens=total_tokens,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_generations=total_generations,
        gate_passes=gate_passes,
        keeps=keeps,
        tokens_per_kept_mutation=tokens_per_kept,
        tokens_per_gate_pass=tokens_per_gate,
        prompt_mass_per_turn=prompt_mass_per_turn,
        recall_calls_total=recall_calls_total,
        recall_calls_per_generation=recall_calls_per_gen,
        recall_tokens_total=recall_tokens_total,
        recall_tokens_per_generation=recall_tokens_per_gen,
        driver_recall_calls=driver_recall_calls,
        model_recall_calls=model_recall_calls,
        recall_empty_calls=recall_empty_calls,
        driver_recall_empty_calls=driver_recall_empty_calls,
        model_recall_empty_calls=model_recall_empty_calls,
        auto_recall_injection_rate=auto_recall_inj_rate,
        model_recall_calls_per_generation=model_recall_per_gen,
        recall_empty_rate=rec_empty_rate,
        mandates_injected_total=mandates_injected_total,
        amnesia_steers_total=amnesia_steers_total,
        gcot_interventions_total=gcot_interventions_total,
        gcot_effective_count=gcot_effective_count,
        gcot_ignored_count=gcot_ignored_count,
        gcot_exhausted_count=gcot_exhausted_count,
        gcot_by_detector=gcot_by_detector,
        route_calls=route_calls_acc,
        route_tokens=route_tokens_acc,
        route_empty=route_empty_acc,
        completion_share=completion_share,
        token_split_available=token_split_available,
        cache_telemetry=extract_cache_telemetry(None),
        tool_mode=dominant_tool_mode,
    )




def format_efficiency_report(receipt_or_cwd: Union[EfficiencyReceipt, Path, str], live: bool = False) -> str:
    """Renders formatted campaign efficiency report."""
    if isinstance(receipt_or_cwd, EfficiencyReceipt):
        receipt = receipt_or_cwd
    else:
        receipt = compute_efficiency_receipt(cwd=receipt_or_cwd)

    lines = []
    lines.append("============================================================")
    if live:
        lines.append("=== GKH CAMPAIGN EFFICIENCY RECEIPT (LIVE IN-FLIGHT) ===")
    else:
        lines.append("=== GKH CAMPAIGN EFFICIENCY RECEIPT & TOKEN TELEMETRY ===")
    lines.append("============================================================")
    lines.append(f"• Campaign Scope:               {receipt.campaign_id or 'ALL'}")
    lines.append(f"• Total Generations:            {receipt.total_generations}")
    if receipt.token_split_available:
        lines.append(f"• Total Tokens Consumed:        {receipt.total_tokens:,} (Prompt: {receipt.prompt_tokens:,} | Completion: {receipt.completion_tokens:,})")
        lines.append(f"• Completion Share:             {receipt.completion_share * 100:.2f}%")
    else:
        lines.append(f"• Total Tokens Consumed:        {receipt.total_tokens:,} (prompt/completion split unavailable — not recorded per direction)")
        lines.append("• Completion Share:             unavailable")
    lines.append(f"• Verified Gate Passes:         {receipt.gate_passes}")
    lines.append(f"• Kept Mutations (results.tsv): {receipt.keeps}")
    
    kept_str = "INF" if receipt.tokens_per_kept_mutation == float("inf") else f"{receipt.tokens_per_kept_mutation:,.1f}"
    gate_str = "INF" if receipt.tokens_per_gate_pass == float("inf") else f"{receipt.tokens_per_gate_pass:,.1f}"
    
    lines.append(f"• tokens_per_kept_mutation:     {kept_str}")
    lines.append(f"• tokens_per_gate_pass:         {gate_str}")
    if receipt.prompt_mass_per_turn is not None:
        lines.append(f"• Mean Prompt Mass per Turn:    {receipt.prompt_mass_per_turn:,.1f} tokens")
    else:
        lines.append("• Mean Prompt Mass per Turn:    unavailable")
    lines.append("------------------------------------------------------------")
    lines.append("=== RECALL INJECTION TELEMETRY (FR1, FR2, FR3) ===")
    lines.append(f"• Total Recall Calls:           {receipt.recall_calls_total} (Driver: {receipt.driver_recall_calls} | Model: {receipt.model_recall_calls})")
    lines.append(f"• Recall Calls / Generation:    {receipt.recall_calls_per_generation:.2f}")
    lines.append(f"• Model Recall / Generation:    {receipt.model_recall_calls_per_generation:.2f}")
    lines.append(f"• Auto-Recall Injection Rate:   {receipt.auto_recall_injection_rate * 100:.1f}%")
    lines.append(f"• Recall Empty Rate:            {receipt.recall_empty_rate * 100:.1f}% ({receipt.recall_empty_calls} empty)")
    lines.append(f"• Total Recall Tokens Injected: {receipt.recall_tokens_total:,}")
    lines.append(f"• Recall Tokens / Generation:   {receipt.recall_tokens_per_generation:.1f}")
    if receipt.route_calls:
        lines.append("• Per-Route Breakdown:")
        for r_name in sorted(receipt.route_calls.keys()):
            r_c = receipt.route_calls[r_name]
            r_t = receipt.route_tokens.get(r_name, 0)
            r_e = receipt.route_empty.get(r_name, 0)
            lines.append(f"  - {r_name:<14}: {r_c} calls | {r_t:,} tokens | {r_e} empty")
    if receipt.verb_calls:
        lines.append("------------------------------------------------------------")
        lines.append("=== VERB USAGE TELEMETRY ===")
        for v_name in sorted(receipt.verb_calls.keys()):
            lines.append(f"• {v_name:<16}: {receipt.verb_calls[v_name]} calls")
    lines.append("------------------------------------------------------------")
    lines.append("=== GCOT INTERVENTION TELEMETRY ===")
    lines.append(f"• Total Interventions:          {receipt.gcot_interventions_total} (Effective: {receipt.gcot_effective_count} | Ignored: {receipt.gcot_ignored_count} | Exhausted: {receipt.gcot_exhausted_count})")
    if receipt.gcot_by_detector:
        lines.append("• Per-Detector Breakdown:")
        for d_name in sorted(receipt.gcot_by_detector.keys()):
            d_stats = receipt.gcot_by_detector[d_name]
            lines.append(f"  - {d_name:<20}: {d_stats.get('total', 0)} total | {d_stats.get('effective', 0)} effective | {d_stats.get('ignored', 0)} ignored | {d_stats.get('exhausted', 0)} exhausted")
    lines.append("------------------------------------------------------------")
    lines.append("=== COMPACTION & AMNESIA STEERS (FR4) ===")
    lines.append(f"• Mandates Injected Total:      {receipt.mandates_injected_total}")
    lines.append(f"• Amnesia Steers Total:         {receipt.amnesia_steers_total}")
    lines.append("------------------------------------------------------------")
    lines.append("=== SERVER-REPORTED CACHE TELEMETRY (FR3) ===")
    cache_info = receipt.cache_telemetry
    if cache_info.get("available"):
        lines.append(f"• Cache Status:                 AVAILABLE")
        lines.append(f"• Server Cached Tokens:         {cache_info.get('cached_tokens', 0):,}")
    else:
        lines.append(f"• Cache Status:                 UNAVAILABLE ({cache_info.get('reason', 'No cache telemetry')})")
    lines.append("============================================================")
    return "\n".join(lines)
