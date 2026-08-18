"""Digester — failure categorization."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .ledger import _fetch_chain
from .llm import complete
from .receipts import parse_tool_json
from .responses import Response, make_response

if TYPE_CHECKING:
    from .kernel import Kernel


def _digest_key(digest_id: str) -> str:
    return f"digest_{digest_id}"


def list_session_ids(kernel: Kernel) -> list[str]:
    """List all session IDs with ledgers in the atheneum DB."""
    if not kernel._atheneum_db.exists():
        return []
    receipts: list = []
    receipt = kernel._run(
        [
            "atheneum",
            "memory-list",
            str(kernel._atheneum_db),
            "--scope",
            "session",
        ],
        receipts,
    )
    if receipt.returncode != 0:
        return []
    parsed = parse_tool_json(receipt.stdout)
    if not parsed:
        return []
    session_ids = []
    for item in parsed.get("items", []):
        name = item.get("name", "")
        if name.startswith("ledger_"):
            session_ids.append(name[len("ledger_"):])
    return session_ids


def _cluster_failures(kernel: Kernel, session_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Deterministically cluster failed ledger entries."""
    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sid in session_ids:
        chain, _ = _fetch_chain(kernel, sid)
        for i, entry in enumerate(chain):
            verdict = entry.get("verdict")
            if verdict not in ("FAIL", "INCONCLUSIVE"):
                continue
            
            kind = entry.get("kind", "unknown")
            payload = entry.get("payload", {})
            error_class = payload.get("error_class", "unknown_error")
            gate = payload.get("failing_gate", "unknown_gate")
            
            cluster_key = f"{kind}:{verdict}:{gate}:{error_class}"
            clusters[cluster_key].append({
                "session_id": sid,
                "sequence": entry.get("sequence", i),
                "entry_hash": entry.get("entry_hash"),
                "messages": payload.get("messages", [])
            })
    return clusters


def digest_failures(kernel: Kernel, digest_id: str, budget: int = 400) -> Response:
    """Digest failures from all ledgers into categories and write to atheneum."""
    out_receipts: list = []
    if not kernel._atheneum_db.exists():
        return make_response("digest_failures", {"error": "atheneum DB missing"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        
    sids = list_session_ids(kernel)
    clusters = _cluster_failures(kernel, sids)
    
    categories = []
    for cluster_key, entries in sorted(clusters.items()):
        trace_ids = [f"{e['session_id']}@{e['sequence']}" for e in entries]
        
        messages_prompt = [
            {"role": "system", "content": "You are a digester. Provide a brief 3-5 word summary label for this failure cluster. Be very concise."}
        ]
        sample_msgs = entries[0]["messages"]
        sample_text = str(sample_msgs)[-500:]
        
        messages_prompt.append({"role": "user", "content": f"Cluster key: {cluster_key}\nSample tail: {sample_text}"})
        
        label, err, _ = complete(messages_prompt, max_tokens=20)
        if err or not label:
            label = cluster_key
        else:
            label = label.strip()
            
        categories.append({
            "cluster_key": cluster_key,
            "label": label,
            "source_trace_ids": trace_ids,
            "count": len(entries)
        })
        
    digest_record = {
        "digest_id": digest_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "categories": categories
    }
    
    store_receipt = kernel._run(
        [
            "atheneum",
            "memory-store",
            str(kernel._atheneum_db),
            _digest_key(digest_id),
            json.dumps(digest_record),
            "--scope",
            "session",
        ],
        out_receipts,
    )
    
    if store_receipt.returncode != 0:
        return make_response("digest_failures", {"error": "failed to store digest"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        
    return make_response("digest_failures", {"digest_id": digest_id, "categories_count": len(categories)}, out_receipts, kernel._dbs(), kernel._git_head, budget)
