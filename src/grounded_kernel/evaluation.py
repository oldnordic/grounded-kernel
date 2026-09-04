"""Campaign-end self-evaluation records."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .receipts import CommandReceipt


HypothesisStatus = Literal["open", "confirmed", "disconfirmed", "superseded"]


@dataclass(frozen=True)
class CampaignHypothesis:
    statement: str
    source: str
    evidence_receipt_ids: list[str]
    status: HypothesisStatus


@dataclass(frozen=True)
class CampaignEvaluation:
    campaign_id: str
    task_statement: str
    terminal_status: str
    started_at: str
    finished_at: str
    hypotheses: list[CampaignHypothesis]
    initial_diagnosis: str | None
    final_root_cause: str | None
    diagnosis_correct: bool | None
    correction: str | None
    verification: dict[str, Any]
    guardrails: dict[str, Any]
    training_export: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _receipt_id(receipt: CommandReceipt | dict) -> str:
    if isinstance(receipt, CommandReceipt):
        data = receipt.to_dict()
    else:
        data = receipt
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalize(text: str | None) -> str:
    if not text:
        return ""
    lowered = text.lower()
    collapsed = re.sub(r"[^a-z0-9_]+", " ", lowered)
    return " ".join(collapsed.split())


def _diagnosis_match(initial: str | None, final: str | None, terminal_status: str) -> tuple[bool | None, str | None]:
    if terminal_status not in {"DONE", "PASS", "RESOLVED"} or not final:
        return None, None
    if not initial:
        return None, "No initial diagnosis was recorded before the final root cause."
    initial_norm = _normalize(initial)
    final_norm = _normalize(final)
    if initial_norm == final_norm:
        return True, None
    initial_terms = {t for t in initial_norm.split() if len(t) >= 4}
    final_terms = {t for t in final_norm.split() if len(t) >= 4}
    shared = initial_terms & final_terms
    if shared and len(shared) >= min(2, len(final_terms)):
        return True, None
    return False, f"Initial diagnosis {initial!r} differed from verified root cause {final!r}."


def _verification_summary(receipts: list[CommandReceipt | dict], verify_cmd: str | None) -> dict[str, Any]:
    ids = [_receipt_id(r) for r in receipts]
    last = receipts[-1] if receipts else None
    if isinstance(last, CommandReceipt):
        returncode = last.returncode
        stdout = last.stdout
        stderr = last.stderr
    elif isinstance(last, dict):
        returncode = last.get("returncode")
        stdout = str(last.get("stdout", ""))
        stderr = str(last.get("stderr", ""))
    else:
        returncode = None
        stdout = ""
        stderr = ""
    output = f"{stdout}\n{stderr}".strip()
    return {
        "verify_cmd": verify_cmd,
        "receipt_ids": ids,
        "returncode": returncode,
        "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest() if output else None,
        "output_bytes": len(output.encode("utf-8")),
    }


def build_campaign_evaluation(
    *,
    campaign_id: str,
    task_statement: str,
    terminal_status: str,
    started_at: str | None = None,
    finished_at: str | None = None,
    initial_diagnosis: str | None = None,
    final_root_cause: str | None = None,
    verification_receipts: list[CommandReceipt | dict] | None = None,
    verify_cmd: str | None = None,
    guardrails: dict[str, Any] | None = None,
    training_export: dict[str, Any] | None = None,
    hypotheses: list[CampaignHypothesis | dict] | None = None,
) -> CampaignEvaluation:
    receipts = list(verification_receipts or [])
    diagnosis_correct, correction = _diagnosis_match(initial_diagnosis, final_root_cause, terminal_status)
    built_hypotheses: list[CampaignHypothesis] = []
    for item in hypotheses or []:
        if isinstance(item, CampaignHypothesis):
            built_hypotheses.append(item)
        else:
            built_hypotheses.append(CampaignHypothesis(
                statement=str(item.get("statement", "")),
                source=str(item.get("source", "campaign")),
                evidence_receipt_ids=[str(x) for x in item.get("evidence_receipt_ids", [])],
                status=item.get("status", "open"),
            ))
    if initial_diagnosis:
        status: HypothesisStatus = "confirmed" if diagnosis_correct is True else ("disconfirmed" if diagnosis_correct is False else "open")
        built_hypotheses.insert(0, CampaignHypothesis(
            statement=initial_diagnosis,
            source="initial_diagnosis",
            evidence_receipt_ids=[_receipt_id(r) for r in receipts],
            status=status,
        ))
    now = datetime.now(timezone.utc).isoformat()
    return CampaignEvaluation(
        campaign_id=campaign_id,
        task_statement=task_statement,
        terminal_status=terminal_status,
        started_at=started_at or now,
        finished_at=finished_at or now,
        hypotheses=built_hypotheses,
        initial_diagnosis=initial_diagnosis,
        final_root_cause=final_root_cause,
        diagnosis_correct=diagnosis_correct,
        correction=correction,
        verification=_verification_summary(receipts, verify_cmd),
        guardrails=dict(guardrails or {}),
        training_export=training_export,
    )


def write_campaign_evaluation(root: Path, evaluation: CampaignEvaluation) -> Path:
    out_dir = root / ".gkh" / "campaigns" / evaluation.campaign_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "evaluation.json"
    out_path.write_text(json.dumps(evaluation.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return out_path


def load_campaign_evaluation(path: Path) -> CampaignEvaluation:
    data = json.loads(path.read_text(encoding="utf-8"))
    hypotheses = [CampaignHypothesis(**h) for h in data.get("hypotheses", [])]
    data["hypotheses"] = hypotheses
    return CampaignEvaluation(**data)
