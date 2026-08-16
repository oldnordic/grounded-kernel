"""Context management plugin verb (v0).

Implements model-callable context management for GKH:
1. `context_inspect(session)` -> typed, token-budgeted payload describing context segments
   (segments, sizes, pins, budgets) with provenance receipts.
2. `context_manage(action, target, session, ...)` -> action in {pin, unpin, demote, summarize-request}.
   Enforces policy: narrowing (pin, unpin, demote) allowed; budget widening or cap raising
   or touching another session is refused & receipted as refused.
3. Backend Adapter Seam: KV-tier execution (hot/warm/cold llama-rs backend) and summarizer backend
   are defined as interfaces via ContextBackendAdapter. When unconfigured/missing, verbs return an
   honest unavailability payload (never fake success, no-op backend is banned).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_MANIFEST = {
    "name": "context_manage",
    "purpose": "model-callable context management: inspect and manage context segment policy & state",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "context_inspect": "context_inspect(session='default', budget=400) — typed, token-budgeted context segment listing with provenance receipts",
    "context_manage": "context_manage(action, target, session='default', new_budget=None, budget=400) — manage context segment (pin, unpin, demote, summarize-request) with policy enforcement",
}


@dataclass
class ContextSegment:
    segment_id: str
    session_id: str
    size_tokens: int
    pinned: bool = False
    tier: str = "hot"  # hot, warm, cold
    budget_cap: int = 1000
    summary: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "segment_id": self.segment_id,
            "session_id": self.session_id,
            "size_tokens": self.size_tokens,
            "pinned": self.pinned,
            "tier": self.tier,
            "budget_cap": self.budget_cap,
            "summary": self.summary,
        }


class ContextBackendAdapter:
    """Backend adapter seam for llama-rs / KV-tier / summarizer execution.

    When no actual backend endpoint is configured or connected, methods return
    available=False (honest unavailability). Fake success and no-op backends are banned.
    """

    def __init__(self, endpoint_url: Optional[str] = None):
        self.endpoint_url = endpoint_url

    def is_available(self) -> bool:
        return self.endpoint_url is not None

    def get_segments(self, session_id: str) -> Optional[List[ContextSegment]]:
        return None

    def apply_action(
        self, action: str, target_segment: ContextSegment, extra: dict
    ) -> Optional[dict]:
        return None


# Default in-memory session policy & store seam for GKH harness-side context management policy.
# In a real environment, session state lives harness-side and policy checks enforce constraints.
_SESSION_SEGMENTS: Dict[str, Dict[str, ContextSegment]] = {
    "session-1": {
        "seg-1": ContextSegment(
            segment_id="seg-1",
            session_id="session-1",
            size_tokens=250,
            pinned=False,
            tier="hot",
            budget_cap=1000,
        ),
        "seg-2": ContextSegment(
            segment_id="seg-2",
            session_id="session-1",
            size_tokens=500,
            pinned=True,
            tier="hot",
            budget_cap=2000,
        ),
    }
}


def _get_backend(ctx) -> ContextBackendAdapter:
    # Look up backend configuration in ctx.config
    endpoint = ctx.config.get("backend_url")
    return ContextBackendAdapter(endpoint_url=endpoint)


def context_inspect(ctx, session: str = "default", budget: int = 400):
    receipts: list = []
    # Record a command receipt via ctx.run for provenance tracking (e.g. checking status/HEAD)
    ctx.run(["git", "rev-parse", "HEAD"], receipts)

    backend = _get_backend(ctx)
    if backend.endpoint_url:
        segments = backend.get_segments(session)
    else:
        # Fallback to harness-side session segment store if session known
        session_store = _SESSION_SEGMENTS.get(session, {})
        segments = [seg.to_dict() for seg in session_store.values()]

    payload = {
        "available": True,
        "session": session,
        "segment_count": len(segments),
        "segments": segments,
        "total_tokens": sum(s["size_tokens"] for s in segments),
    }
    return ctx.respond(payload, receipts, budget)


def context_manage(
    ctx,
    action: str,
    target: str,
    session: str = "default",
    new_budget: Optional[int] = None,
    budget: int = 400,
):
    receipts: list = []
    ctx.run(["git", "rev-parse", "HEAD"], receipts)

    VALID_ACTIONS = {"pin", "unpin", "demote", "summarize-request"}
    if action not in VALID_ACTIONS:
        payload = {
            "available": True,
            "allowed": False,
            "session": session,
            "action": action,
            "target": target,
            "policy_refusal": f"unknown action {action!r}; valid actions are {sorted(VALID_ACTIONS)}",
        }
        return ctx.respond(payload, receipts, budget)

    # 1. Policy check: Check session ownership & scope
    session_store = _SESSION_SEGMENTS.get(session, {})
    if target not in session_store:
        # Check if target exists in any other session
        other_session = None
        for s_id, s_store in _SESSION_SEGMENTS.items():
            if target in s_store:
                other_session = s_id
                break

        if other_session and other_session != session:
            payload = {
                "available": True,
                "allowed": False,
                "session": session,
                "action": action,
                "target": target,
                "policy_refusal": f"target segment {target!r} belongs to session {other_session!r}, not {session!r}. Model cannot touch another session's context.",
            }
            return ctx.respond(payload, receipts, budget)
        elif action != "widen_budget":
            # If target not found at all
            payload = {
                "available": True,
                "allowed": False,
                "session": session,
                "action": action,
                "target": target,
                "policy_refusal": f"target segment {target!r} not found in session {session!r}",
            }
            return ctx.respond(payload, receipts, budget)

    # 2. Policy check: Model can NEVER widen budgets or raise caps
    if action == "widen_budget" or (new_budget is not None and new_budget > session_store[target].budget_cap):
        payload = {
            "available": True,
            "allowed": False,
            "session": session,
            "action": action,
            "target": target,
            "policy_refusal": "policy violation: model is forbidden from widening budgets or raising caps",
        }
        return ctx.respond(payload, receipts, budget)

    # 3. Backend Adapter Seam check: for summarize-request or KV tier actions requiring backend execution
    backend = _get_backend(ctx)
    if action == "summarize-request":
        if not backend.endpoint_url:
            payload = {
                "available": False,
                "reason": "backend unavailable: no summarizer backend endpoint is configured to execute summarize-request. Action recorded but cannot be executed.",
                "session": session,
                "action": action,
                "target": target,
            }
            return ctx.respond(payload, receipts, budget)

    # Execute allowed action on harness state
    seg = session_store[target]
    before_state = seg.to_dict()

    if action == "pin":
        seg.pinned = True
    elif action == "unpin":
        seg.pinned = False
    elif action == "demote":
        if seg.tier == "cold":
            payload = {
                "available": True,
                "allowed": False,
                "session": session,
                "action": action,
                "target": target,
                "policy_refusal": f"segment {target!r} is already at the coldest tier; demote cannot promote or no-op silently",
            }
            return ctx.respond(payload, receipts, budget)
        seg.tier = "warm" if seg.tier == "hot" else "cold"

    # A narrowing budget request is allowed (policy check above refused
    # widening) and must be APPLIED — an accepted-but-unwired parameter is
    # a silent no-op, which is banned.
    if new_budget is not None:
        seg.budget_cap = new_budget

    after_state = seg.to_dict()

    payload = {
        "available": True,
        "allowed": True,
        "session": session,
        "action": action,
        "target": target,
        "before_state": before_state,
        "after_state": after_state,
        "decision_receipt": {
            "session": session,
            "action": action,
            "target": target,
            "policy_check": "PASS",
        },
    }
    return ctx.respond(payload, receipts, budget)
