"""Response envelope: honesty and token-cost pillars made structural.

Rules enforced here, by construction:

- Every verb response carries a Provenance object. It is a required
  positional field of Response — omitting it raises TypeError at the call
  site, so a response without provenance is impossible to construct.
- Provenance validates that every command entry is a real CommandReceipt.
- Every response carries token_estimate, computed as len(JSON(payload)) // 4.
  This is a heuristic ESTIMATE, labeled as such on the object.
- Every response passes through budget enforcement: lists (and, as a last
  resort, long strings) are truncated until the payload estimate fits the
  budget, and the payload is stamped with `truncated: true` plus a note
  saying what happened. Silent truncation does not exist.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from .errors import KernelError
from .receipts import CommandReceipt

ESTIMATE_METHOD = "len(json.dumps(payload)) // 4 — heuristic chars-to-tokens estimate"


@dataclass
class Provenance:
    """Where the answer came from. Mandatory on every response."""

    commands: list  # list[CommandReceipt]; may be empty only when no command was applicable
    timestamp: str  # ISO-8601 UTC, when the response was assembled
    dbs: dict  # {"magellan": path, "atheneum": path}
    git_head: str | None  # HEAD of the kernel's cwd, None if not a git repo

    def __post_init__(self):
        if not isinstance(self.timestamp, str) or not self.timestamp:
            raise KernelError("Provenance requires a non-empty timestamp.")
        if not isinstance(self.commands, list) or not all(
            isinstance(c, CommandReceipt) for c in self.commands
        ):
            raise KernelError(
                "Provenance.commands must be a list of CommandReceipt objects; "
                "hand-written provenance is a kernel bug."
            )

    def to_dict(self) -> dict:
        return {
            "commands": [c.to_dict() for c in self.commands],
            "timestamp": self.timestamp,
            "dbs": dict(self.dbs),
            "git_head": self.git_head,
        }


@dataclass
class Response:
    """What a verb returns. `payload` is the model-facing packet; full raw
    command output lives in provenance.commands (audit material)."""

    verb: str
    payload: dict
    provenance: Provenance  # required — no default, by design
    token_estimate: int
    budget: int
    truncated: bool
    estimate_method: str = ESTIMATE_METHOD

    @property
    def ok(self) -> bool:
        return not bool(self.payload.get("error"))

    @property
    def receipts(self) -> list:
        return self.provenance.commands

    def __getitem__(self, key):
        if isinstance(key, slice):
            return str(self)[key]
        return self.payload[key]

    def get(self, key, default=None):
        if isinstance(self.payload, dict):
            return self.payload.get(key, default)
        return default

    def __contains__(self, key):
        if isinstance(self.payload, dict):
            return key in self.payload
        return False

    def to_dict(self) -> dict:
        return {
            "verb": self.verb,
            "payload": self.payload,
            "token_estimate": self.token_estimate,
            "estimate_method": self.estimate_method,
            "budget": self.budget,
            "truncated": self.truncated,
            "provenance": self.provenance.to_dict(),
        }

    def __repr__(self) -> str:
        flag = " truncated" if self.truncated else ""
        return (
            f"<Response {self.verb}: ~{self.token_estimate} tok"
            f" (budget {self.budget}){flag}, {len(self.provenance.commands)} receipts>"
        )

    def __str__(self) -> str:
        return json.dumps(self.payload, indent=2, default=str)


def _estimate(payload: dict) -> int:
    return len(json.dumps(payload, default=str)) // 4


def _longest_list(node, best: list):
    if isinstance(node, list):
        if best[0] is None or len(node) > len(best[0]):
            best[0] = node
        for item in node:
            _longest_list(item, best)
    elif isinstance(node, dict):
        for value in node.values():
            _longest_list(value, best)


def _longest_string_ref(node, best: list):
    """Track (container, key) holding the longest string value."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "truncation_note":
                continue  # never shrink the marker that explains the shrinking
            if isinstance(value, str):
                if best[0] is None or len(value) > len(best[0][0][best[0][1]]):
                    best[0] = (node, key)
            else:
                _longest_string_ref(value, best)
    elif isinstance(node, list):
        for item in node:
            _longest_string_ref(item, best)


def _shrink(payload: dict, budget: int) -> bool:
    """One truncation pass. Returns True if anything was dropped."""
    truncated = False
    for _ in range(100_000):  # iteration cap: progress is guaranteed per step
        if _estimate(payload) <= budget:
            break
        best_list: list = [None]
        _longest_list(payload, best_list)
        if best_list[0] is not None and len(best_list[0]) > 1:
            best_list[0].pop()
            truncated = True
            continue
        best_str: list = [None]
        _longest_string_ref(payload, best_str)
        if best_str[0] is not None and len(best_str[0][0][best_str[0][1]]) > 80:
            container, key = best_str[0]
            container[key] = container[key][: len(container[key]) // 2]
            truncated = True
            continue
        break  # nothing left to shrink; the marker reports this honestly
    return truncated


def enforce_budget(payload: dict, budget: int) -> bool:
    """Shrink payload until its estimate fits budget. Returns truncated flag.

    Best-effort: the mandatory truncation marker itself costs tokens, so a
    tiny budget can still be exceeded by the marker's floor. The marker is
    never removed to meet a budget.
    """
    truncated = _shrink(payload, budget)
    if truncated:
        payload["truncated"] = True
        payload["truncation_note"] = (
            f"payload exceeded budget={budget} tokens ({ESTIMATE_METHOD}); "
            "list items and/or string content were dropped. Re-call with a "
            "larger budget or a narrower query for the rest."
        )
        _shrink(payload, budget)  # second pass absorbs the marker's own cost
    return truncated


def make_response(
    verb: str,
    payload: dict,
    receipts: list,
    dbs: dict,
    git_head: str | None,
    budget: int,
) -> Response:
    """Single construction path for all verb responses.

    Budget enforcement happens here so no verb can forget it.
    """
    truncated = enforce_budget(payload, budget)
    provenance = Provenance(
        commands=list(receipts),
        timestamp=datetime.now(timezone.utc).isoformat(),
        dbs=dict(dbs),
        git_head=git_head,
    )
    return Response(
        verb=verb,
        payload=payload,
        provenance=provenance,
        token_estimate=_estimate(payload),
        budget=budget,
        truncated=truncated,
    )
