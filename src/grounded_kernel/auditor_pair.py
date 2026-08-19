"""LLM Auditor Pair — Adversarial, Evolving Layer over a Deterministic Floor.

The pair wraps the deterministic checks, adds a cheat signature scan, and allows LLM
auditors to review and downgrade (but never upgrade) verdicts.
"""

from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .errors import KernelError
from .receipts import CommandReceipt, parse_tool_json
from .responses import Response, make_response
from .audit import _source_files

if TYPE_CHECKING:
    from .kernel import Kernel


def _hash_receipt(receipt: CommandReceipt | dict) -> str:
    """Compute a deterministic hash for a command receipt."""
    if isinstance(receipt, CommandReceipt):
        d = receipt.to_dict()
    else:
        d = receipt
    canonical = json.dumps(d, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compute_content_hash(
    root: Path,
    task_statement: str = "",
    claims: list[dict] | None = None,
    session_id: str = "",
) -> str:
    h = hashlib.sha256()
    language, files = _source_files(root)
    # Sort files for deterministic hash
    for f in sorted(files):
        h.update(str(f.relative_to(root)).encode("utf-8"))
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
    if claims:
        canonical_claims = json.dumps(claims, separators=(",", ":"), sort_keys=True)
        h.update(canonical_claims.encode("utf-8"))
    if task_statement:
        h.update(task_statement.encode("utf-8"))
    if session_id:
        h.update(session_id.encode("utf-8"))
    return h.hexdigest()


def _audit_key(content_hash: str) -> str:
    return f"audit_{content_hash}"


def _cheat_key(slug: str) -> str:
    return f"cheat_{slug}"


def _fetch_record(kernel: Kernel, key: str, receipts: list) -> dict | None:
    if not kernel._atheneum_db.exists():
        return None
    r = kernel._run(
        [
            "atheneum",
            "memory-get",
            str(kernel._atheneum_db),
            key,
            "--scope",
            "session",
        ],
        receipts,
    )
    if r.returncode != 0:
        return None
    parsed = parse_tool_json(r.stdout)
    if not parsed:
        return None
    items = parsed.get("items", [])
    if not items:
        return None
    content_str = items[0].get("data", {}).get("content")
    if not content_str:
        return None
    try:
        data = json.loads(content_str)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    return None


def _store_record(kernel: Kernel, key: str, data: dict, receipts: list) -> bool:
    if not kernel._atheneum_db.exists():
        return False
    r = kernel._run(
        [
            "atheneum",
            "memory-store",
            str(kernel._atheneum_db),
            key,
            json.dumps(data),
            "--scope",
            "session",
        ],
        receipts,
    )
    return r.returncode == 0


def _list_cheats(kernel: Kernel, receipts: list) -> list[dict]:
    if not kernel._atheneum_db.exists():
        return []
    r = kernel._run(
        [
            "atheneum",
            "memory-list",
            str(kernel._atheneum_db),
            "--scope",
            "session",
        ],
        receipts,
    )
    if r.returncode != 0:
        return []
    parsed = parse_tool_json(r.stdout)
    if not parsed:
        return []
    cheats = []
    for item in parsed.get("items", []):
        key = item.get("name", "")
        if key.startswith("cheat_"):
            try:
                cheat_data = json.loads(item.get("data", {}).get("content", "{}"))
                cheats.append(cheat_data)
            except json.JSONDecodeError:
                pass
    return cheats


def audit_pair(
    kernel: Kernel,
    path: str,
    task_statement: str,
    claims: list[dict] | None = None,
    budget: int = 1200,
    reviewer=None,
    session_id: str | None = None,
) -> Response:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise KernelError(f"audit target is not a directory: {root}")
    
    receipts: list = []
    if session_id is None:
        session_id = getattr(kernel, "_session_id", "default_session")
    content_hash = _compute_content_hash(root, task_statement, claims, session_id=session_id)
    
    cached = _fetch_record(kernel, _audit_key(content_hash), receipts)
    if cached:
        payload = cached.copy()
        payload["cached"] = True
        return make_response(
            "audit_pair",
            payload,
            receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    # 1. Deterministic floors
    deliverables_res = kernel.audit_deliverables(path, claims, budget=budget)
    security_res = kernel.audit_security(path, budget=budget)
    receipts.extend(deliverables_res.provenance.commands)
    receipts.extend(security_res.provenance.commands)

    # 2. Cheat signature scan
    cheats = _list_cheats(kernel, receipts)
    language, files = _source_files(root)
    cheat_hits = []
    for f in files:
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for cheat in cheats:
            sig = cheat.get("signature")
            if sig:
                # signature can be a string literal or regex. 
                # we will try re.search
                try:
                    if re.search(sig, text):
                        cheat_hits.append({
                            "file": str(f.relative_to(root)),
                            "signature": sig,
                            "description": cheat.get("description", "Unknown cheat")
                        })
                except re.error:
                    # fallback to literal search
                    if sig in text:
                        cheat_hits.append({
                            "file": str(f.relative_to(root)),
                            "signature": sig,
                            "description": cheat.get("description", "Unknown cheat")
                        })
    
    deliv_verdict = deliverables_res.payload.get("verdict", "INCONCLUSIVE")
    sec_verdict = security_res.payload.get("verdict", "INCONCLUSIVE")
    
    if "FAIL" in (deliv_verdict, sec_verdict) or cheat_hits:
        pair_verdict = "FAIL"
    elif "INCONCLUSIVE" in (deliv_verdict, sec_verdict):
        pair_verdict = "INCONCLUSIVE"
    else:
        pair_verdict = "PASS"

    payload = {
        "content_hash": content_hash,
        "task_statement": task_statement,
        "verdict": pair_verdict,
        "floor_verdict": pair_verdict,
        "deliverables_verdict": deliv_verdict,
        "security_verdict": sec_verdict,
        "cheat_hits": cheat_hits,
        "deliverables_payload": deliverables_res.payload,
        "security_payload": security_res.payload,
        "receipt_hashes": [_hash_receipt(r) for r in receipts],
        "cached": False,
    }

    _store_record(kernel, _audit_key(content_hash), payload, receipts)

    if reviewer:
        downgrade_verdict, reasoning = reviewer(pair_verdict, receipts, task_statement)
        if downgrade_verdict:
            review_resp = record_review(kernel, content_hash, "LLM_Auditor", downgrade_verdict, reasoning, budget=budget)
            receipts.extend(review_resp.provenance.commands)
            if "error" in review_resp.payload:
                # The reviewer spoke but the review could not be recorded
                # (e.g. atheneum unavailable). Surface that honestly instead
                # of silently keeping the floor verdict.
                payload["reviewer_applied"] = False
                payload["reviewer_error"] = review_resp.payload["error"]
            else:
                payload["reviewer_applied"] = True
                payload["verdict"] = review_resp.payload.get("effective_verdict", pair_verdict)
                payload["stated_reasoning"] = review_resp.payload.get("stated_reasoning")

    return make_response(
        "audit_pair",
        payload,
        receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )


def record_review(
    kernel: Kernel,
    audit_id: str,
    reviewer: str,
    verdict: str,
    reasoning: str,
    budget: int = 400,
) -> Response:
    if not reviewer:
        return make_response(
            "record_review",
            {"error": "reviewer must be non-empty"},
            [],
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    receipts: list = []
    record = _fetch_record(kernel, _audit_key(audit_id), receipts)
    if not record:
        return make_response(
            "record_review",
            {"error": f"no audit record found for hash {audit_id}"},
            receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    floor_verdict = record.get("floor_verdict") or record.get("verdict", "INCONCLUSIVE")
    if verdict not in ("PASS", "FAIL", "INCONCLUSIVE"):
        return make_response(
            "record_review",
            {"error": f"verdict must be exactly PASS, FAIL, or INCONCLUSIVE; got {verdict!r}"},
            receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )
    # Rank: FAIL < INCONCLUSIVE < PASS. A review may only keep or downgrade
    # the CURRENT standing verdict (never lift it back), and the floor caps
    # every verdict absolutely — a FAIL floor can never be moved upward.
    rank = {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}
    current = record.get("verdict", floor_verdict)
    effective_verdict = verdict if rank[verdict] < rank[current] else current
    if rank[floor_verdict] < rank[effective_verdict]:
        effective_verdict = floor_verdict
    override_attempted = rank[verdict] > rank[effective_verdict]

    review_data = {
        "reviewer": reviewer,
        "verdict_claimed": verdict,
        "effective_verdict": effective_verdict,
        "override_attempted": override_attempted,
        "stated_reasoning": {
            "text": reasoning,
            "caveat": "evidence of what the model said, not proof of what it did — the receipt is the anchor"
        },
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    
    # Update the record with the effective verdict if it downgraded
    record["verdict"] = effective_verdict
    record.setdefault("reviews", []).append(review_data)
    
    # Store updated record
    _store_record(kernel, _audit_key(audit_id), record, receipts)

    payload = {
        "content_hash": audit_id,
        "reviewer": reviewer,
        "effective_verdict": effective_verdict,
        "override_attempted": override_attempted,
        "stated_reasoning": review_data["stated_reasoning"]
    }
    return make_response(
        "record_review",
        payload,
        receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )


def record_cheat(
    kernel: Kernel,
    description: str,
    signature: str,
    evidence_receipts: list[str],
    budget: int = 400,
) -> Response:
    if not evidence_receipts:
        return make_response(
            "record_cheat",
            {"error": "evidence_receipts must be non-empty (a cheat is recorded only when OBSERVED, never imagined)"},
            [],
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    slug = hashlib.sha256(signature.encode("utf-8")).hexdigest()[:16]
    cheat_data = {
        "description": description,
        "signature": signature,
        "evidence_receipts": evidence_receipts,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

    receipts: list = []
    success = _store_record(kernel, _cheat_key(slug), cheat_data, receipts)

    if not success:
        return make_response(
            "record_cheat",
            {"error": "failed to store cheat signature (atheneum CLI error or unavailable)"},
            receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    return make_response(
        "record_cheat",
        {"status": "recorded", "slug": slug, "description": description},
        receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )
