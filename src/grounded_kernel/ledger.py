"""Verdict ledger. Append-only, hash-chained."""

from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .receipts import CommandReceipt, parse_tool_json
from .responses import make_response

if TYPE_CHECKING:
    from .kernel import Kernel


class LedgerJournalCorrupt(Exception):
    """Local ledger journal exists but cannot be parsed as a valid JSONL chain."""


def _hash_receipt(receipt: CommandReceipt | dict) -> str:
    """Compute or return the deterministic hash for a command receipt."""
    if isinstance(receipt, CommandReceipt):
        if receipt.sha256:
            return receipt.sha256
        d = receipt.to_dict()
    else:
        if isinstance(receipt, dict) and receipt.get("sha256"):
            return str(receipt["sha256"])
        d = receipt

    # Use sort_keys=True and compact separators to ensure a canonical JSON representation
    canonical = json.dumps(d, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compute_entry_hash(entry_dict: dict) -> str:
    """Compute the entry_hash over all fields except entry_hash itself."""
    d = {k: v for k, v in entry_dict.items() if k not in ("entry_hash", "payload_full", "receipts")}
    canonical = json.dumps(d, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ledger_key(session_id: str) -> str:
    return f"ledger_{session_id}"


def _fetch_chain(
    kernel: Kernel, session_id: str
) -> tuple[list[dict], CommandReceipt | None]:
    """Fetch the ledger chain for a session. Returns (chain, receipt)."""
    journal_path = Path(kernel._cwd) / ".gkh" / "ledger" / f"{session_id}.jsonl"
    if journal_path.exists():
        try:
            with journal_path.open("r", encoding="utf-8") as jf:
                chain = []
                for line in jf:
                    if line.strip():
                        item = json.loads(line)
                        item.pop("payload_full", None)
                        chain.append(item)
            return chain, None
        except Exception as exc:
            raise LedgerJournalCorrupt(f"local journal is corrupt: {journal_path}: {exc}") from exc

    if not kernel._atheneum_db.exists():
        return [], None

    receipts: list = []
    receipt = kernel._run(
        [
            "atheneum",
            "memory-get",
            str(kernel._atheneum_db),
            _ledger_key(session_id),
            "--scope",
            "session",
        ],
        receipts,
    )

    if receipt.returncode != 0:
        return [], receipt

    parsed = parse_tool_json(receipt.stdout)
    if not parsed:
        return [], receipt

    items = parsed.get("items", [])
    if not items:
        return [], receipt

    content_str = items[0].get("data", {}).get("content")
    if not content_str:
        return [], receipt

    try:
        chain = json.loads(content_str)
        if isinstance(chain, list):
            return chain, receipt
    except json.JSONDecodeError:
        return [], receipt

    return [], receipt


def ledger_append(
    kernel: Kernel,
    session_id: str,
    kind: str,
    verdict: str | None,
    payload: dict,
    receipts: list,
    budget: int = 400,
):
    """Append a new entry to the hash-chained ledger for a session."""
    chain, fetch_receipt = _fetch_chain(kernel, session_id)
    out_receipts = [fetch_receipt] if fetch_receipt else []

    if not chain:
        seq = 0
        prev_hash = "0" * 64
    else:
        last = chain[-1]
        seq = last["sequence"] + 1
        prev_hash = last["entry_hash"]

    receipt_dicts = [
        r.to_dict() if isinstance(r, CommandReceipt) else r
        for r in receipts
    ]
    receipt_hashes = [_hash_receipt(r) for r in receipt_dicts]

    entry = {
        "session_id": session_id,
        "sequence": seq,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "verdict": verdict,
        "payload": payload,
        "receipt_hashes": receipt_hashes,
        "prev_hash": prev_hash,
    }

    # argv has a hard OS limit (E2BIG): a long agent-loop history made
    # json.dumps(chain) too large to pass to the atheneum CLI and crashed
    # completed runs. Full payloads live in a local JSONL journal; the
    # atheneum-stored chain carries a digest reference instead. entry_hash is
    # computed over the stored (digested) form, and the digest commits to the
    # full payload bytes — integrity is two-hop and verifiable.
    journal_dir = Path(kernel._cwd) / ".gkh" / "ledger"
    journal_dir.mkdir(parents=True, exist_ok=True)
    journal_path = journal_dir / f"{session_id}.jsonl"

    receipts_dir = journal_dir / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    for r_dict, r_hash in zip(receipt_dicts, receipt_hashes):
        r_file = receipts_dir / f"{r_hash}.json"
        if not r_file.exists():
            r_file.write_text(json.dumps(r_dict), encoding="utf-8")

    full_payload = entry["payload"]
    payload_str = json.dumps(full_payload)
    if len(payload_str) > 16_000:
        entry["payload"] = {
            "_digest": hashlib.sha256(payload_str.encode()).hexdigest(),
            "_bytes": len(payload_str),
            "_journal": str(journal_path),
        }

    entry["entry_hash"] = _compute_entry_hash(entry)

    chain.append(entry)

    with journal_path.open("a", encoding="utf-8") as jf:
        jf.write(json.dumps({**entry, "payload_full": full_payload, "receipts": receipt_dicts}) + "\n")

    if kernel._atheneum_db.exists():
        store_receipt = kernel._run(
            [
                "atheneum",
                "memory-store",
                str(kernel._atheneum_db),
                _ledger_key(session_id),
                json.dumps(chain),
                "--scope",
                "session",
            ],
            out_receipts,
        )

        parsed = parse_tool_json(store_receipt.stdout)
        if parsed is None or store_receipt.returncode != 0:
            err_payload = {
                "available": True,
                "error": "atheneum CLI failed to store ledger",
                "returncode": store_receipt.returncode,
                "stderr_tail": store_receipt.stderr[-300:]
                if len(store_receipt.stderr) > 300
                else store_receipt.stderr,
            }
            return make_response(
                "ledger_append",
                err_payload,
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
    else:
        err_payload = {
            "available": False,
            "reason": f"no atheneum DB at {kernel._atheneum_db}; ledger is unavailable.",
        }
        return make_response(
            "ledger_append",
            err_payload,
            out_receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    success_payload = {
        "available": True,
        "session_id": session_id,
        "appended": True,
        "sequence": seq,
        "entry_hash": entry["entry_hash"],
    }
    return make_response(
        "ledger_append",
        success_payload,
        out_receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )


def ledger_verify(kernel: Kernel, session_id: str, budget: int = 400):
    """Verify the integrity of a session's hash-chained ledger."""
    out_receipts = []

    try:
        chain, receipt = _fetch_chain(kernel, session_id)
    except LedgerJournalCorrupt as exc:
        fail_payload = {
            "available": True,
            "session_id": session_id,
            "verdict": "FAIL",
            "reason": str(exc),
        }
        return make_response(
            "ledger_verify", fail_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
        )

    if not chain and not kernel._atheneum_db.exists():
        err_payload = {
            "available": False,
            "reason": f"no atheneum DB at {kernel._atheneum_db}; ledger verify is unavailable.",
        }
        return make_response(
            "ledger_verify", err_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
        )

    if receipt:
        out_receipts.append(receipt)

    if receipt and receipt.returncode != 0 and "not found" not in receipt.stderr.lower():
        err_payload = {
            "available": True,
            "error": "atheneum CLI failed to fetch ledger",
            "stderr_tail": receipt.stderr[-300:]
            if len(receipt.stderr) > 300
            else receipt.stderr,
        }
        return make_response(
            "ledger_verify", err_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
        )

    if not chain:
        inconclusive_payload = {
            "available": True,
            "session_id": session_id,
            "verdict": "INCONCLUSIVE",
            "reason": "unknown or empty session chain",
        }
        return make_response(
            "ledger_verify",
            inconclusive_payload,
            out_receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    expected_prev = "0" * 64
    expected_seq = 0

    for i, entry in enumerate(chain):
        if entry["sequence"] != expected_seq:
            fail_payload = {
                "available": True,
                "session_id": session_id,
                "verdict": "FAIL",
                "reason": f"sequence gap detected at index {i}: expected {expected_seq}, got {entry['sequence']}",
            }
            return make_response(
                "ledger_verify", fail_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
            )

        if entry["prev_hash"] != expected_prev:
            fail_payload = {
                "available": True,
                "session_id": session_id,
                "verdict": "FAIL",
                "reason": f"broken prev_hash linkage at index {i} (seq {entry['sequence']})",
            }
            return make_response(
                "ledger_verify", fail_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
            )

        computed_hash = _compute_entry_hash(entry)
        if entry["entry_hash"] != computed_hash:
            fail_payload = {
                "available": True,
                "session_id": session_id,
                "verdict": "FAIL",
                "reason": f"hash mismatch at index {i} (seq {entry['sequence']}): tampered data",
            }
            return make_response(
                "ledger_verify", fail_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
            )

        expected_prev = computed_hash
        expected_seq += 1

    pass_payload = {
        "available": True,
        "session_id": session_id,
        "verdict": "PASS",
        "reason": "chain verified successfully",
        "entries": len(chain),
    }
    return make_response(
        "ledger_verify", pass_payload, out_receipts, kernel._dbs(), kernel._git_head, budget
    )


def load_session_receipt(kernel: Kernel, session_id: str, receipt_id: str) -> dict | None:
    """Find a receipt by its hash ID from the session journal, receipts store, or atheneum."""
    # 1. Direct receipt store file
    r_file = Path(kernel._cwd) / ".gkh" / "ledger" / "receipts" / f"{receipt_id}.json"
    if r_file.exists():
        try:
            return json.loads(r_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    # 2. Session journal file
    journal_path = Path(kernel._cwd) / ".gkh" / "ledger" / f"{session_id}.jsonl"
    if journal_path.exists():
        try:
            with journal_path.open("r", encoding="utf-8") as jf:
                for line in jf:
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    for r in item.get("receipts", []):
                        if _hash_receipt(r) == receipt_id:
                            return r
                    for field in ("payload_full", "payload"):
                        p = item.get(field)
                        if isinstance(p, dict):
                            for r in p.get("receipts", []):
                                if _hash_receipt(r) == receipt_id:
                                    return r
        except Exception:
            pass

    # 3. Atheneum memory-get fallback
    if kernel._atheneum_db.exists():
        receipts_out: list = []
        r_rec = kernel._run(
            [
                "atheneum",
                "memory-get",
                str(kernel._atheneum_db),
                f"receipt_{receipt_id}",
                "--scope",
                "session",
            ],
            receipts_out,
        )
        if r_rec.returncode == 0:
            parsed = parse_tool_json(r_rec.stdout)
            if parsed:
                items = parsed.get("items", [])
                if items:
                    content_str = items[0].get("data", {}).get("content")
                    if content_str:
                        try:
                            return json.loads(content_str)
                        except Exception:
                            pass

    return None
