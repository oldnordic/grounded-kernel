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

Session state source (W2, 2026-09-02; orphan evidence:
docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md section 6): the
plugin reads the kernel's live episode registry (`kernel._context_sessions`,
session id -> PagerSessionView), which run_agent_loop populates at episode
start and clears at episode end. The previous hardcoded `_SESSION_SEGMENTS`
demo map was removed entirely: answering from demo data violates the zero-fake
contract the moment anyone calls the verb. Where ContextPager has no real
mechanism for a requested action (pinning a compacted card, per-segment budget
caps, tier demotion), the verb refuses honestly with an explicit payload -
it never simulates a state change.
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


def _get_backend(ctx) -> ContextBackendAdapter:
    # Look up backend configuration in ctx.config
    endpoint = ctx.config.get("backend_url")
    return ContextBackendAdapter(endpoint_url=endpoint)


def _live_registry(ctx) -> dict:
    """The kernel's live episode session registry (session id -> PagerSessionView)."""
    return getattr(ctx.kernel, "_context_sessions", None) or {}


def _find_segment_in_other_session(registry: dict, session: str, target: str) -> Optional[str]:
    """Return the other live session id owning `target`, or None."""
    for s_id, view in registry.items():
        if s_id == session:
            continue
        if any(seg["segment_id"] == target for seg in view.segment_dicts()):
            return s_id
    return None


def context_inspect(ctx, session: str = "default", budget: int = 400):
    receipts: list = []
    # Record a command receipt via ctx.run for provenance tracking (e.g. checking status/HEAD)
    ctx.run(["git", "rev-parse", "HEAD"], receipts)

    backend = _get_backend(ctx)
    if backend.endpoint_url:
        segments = backend.get_segments(session)
        if segments is None:
            payload = {
                "available": False,
                "session": session,
                "reason": "backend endpoint is configured but returned no segment data; refusing to answer from anything else",
            }
            return ctx.respond(payload, receipts, budget)
        seg_dicts = [s.to_dict() for s in segments]
        payload = {
            "available": True,
            "session": session,
            "segment_count": len(seg_dicts),
            "segments": seg_dicts,
            "total_tokens": sum(s["size_tokens"] for s in seg_dicts),
        }
        return ctx.respond(payload, receipts, budget)

    view = _live_registry(ctx).get(session)
    if view is None:
        payload = {
            "available": False,
            "session": session,
            "reason": (
                f"no live episode session {session!r} is registered on this kernel. "
                "context_inspect answers from a running episode's real pager state, "
                "never from static demo data."
            ),
        }
        return ctx.respond(payload, receipts, budget)

    seg_dicts = view.segment_dicts()
    payload = {
        "available": True,
        "session": session,
        "segment_count": len(seg_dicts),
        "segments": seg_dicts,
        "total_tokens": sum(s["size_tokens"] for s in seg_dicts),
        "cold_store_nodes": view.cold_store_node_count(),
        "max_prompt_tokens": view.pager.max_prompt_tokens,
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

    # 1. Session resolution against the live registry.
    registry = _live_registry(ctx)
    view = registry.get(session)
    if view is None:
        other_session = _find_segment_in_other_session(registry, session, target)
        if other_session is not None:
            payload = {
                "available": True,
                "allowed": False,
                "session": session,
                "action": action,
                "target": target,
                "policy_refusal": f"target segment {target!r} belongs to session {other_session!r}, not {session!r}. Model cannot touch another session's context.",
            }
            return ctx.respond(payload, receipts, budget)
        payload = {
            "available": True,
            "allowed": False,
            "session": session,
            "action": action,
            "target": target,
            "policy_refusal": f"no live episode session {session!r} is registered on this kernel; there is no real session state to manage",
        }
        return ctx.respond(payload, receipts, budget)

    segments = {seg["segment_id"]: seg for seg in view.segment_dicts()}
    if target not in segments:
        other_session = _find_segment_in_other_session(registry, session, target)
        if other_session is not None:
            payload = {
                "available": True,
                "allowed": False,
                "session": session,
                "action": action,
                "target": target,
                "policy_refusal": f"target segment {target!r} belongs to session {other_session!r}, not {session!r}. Model cannot touch another session's context.",
            }
            return ctx.respond(payload, receipts, budget)
        payload = {
            "available": True,
            "allowed": False,
            "session": session,
            "action": action,
            "target": target,
            "policy_refusal": f"target segment {target!r} not found in live session {session!r}",
        }
        return ctx.respond(payload, receipts, budget)

    seg = segments[target]

    # 2. Policy check: Model can NEVER widen budgets or raise caps.
    if new_budget is not None and new_budget > seg["budget_cap"]:
        payload = {
            "available": True,
            "allowed": False,
            "session": session,
            "action": action,
            "target": target,
            "policy_refusal": "policy violation: model is forbidden from widening budgets or raising caps",
        }
        return ctx.respond(payload, receipts, budget)

    # 3. Backend Adapter Seam check: summarize-request requires a summarizer backend.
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

    # 4. Honest mechanism check. ContextPager manages segments by construction
    # (system+task pinned, tail verbatim, compacted turns rebuilt per call) and
    # exposes no pin/unpin/demote/per-segment-budget mutation API. Any action
    # without a real pager mechanism is refused explicitly - a simulated
    # before/after state would be a fake success, which is banned.
    if new_budget is not None:
        payload = {
            "available": False,
            "session": session,
            "action": action,
            "target": target,
            "reason": (
                "per-segment budget caps do not exist in ContextPager: the only real cap is the "
                "episode-wide max_prompt_tokens, which the model may not change. No narrowing was applied."
            ),
        }
        return ctx.respond(payload, receipts, budget)

    if action == "pin":
        if seg["pinned"]:
            reason = (
                f"segment {target!r} is pinned by construction in ContextPager; "
                "executing a pin would be a no-op reported as success, which is banned"
            )
        else:
            reason = (
                f"ContextPager has no mechanism to pin segment {target!r}: "
                "pinned state is derived from message position (system/task), not settable per segment"
            )
    elif action == "unpin":
        reason = (
            f"ContextPager has no mechanism to unpin segment {target!r}: "
            "pinned state is derived from message position (system/task), not settable per segment"
        )
    elif action == "demote":
        reason = (
            f"ContextPager has no tier mechanism for live segments to demote {target!r}: "
            "hot/cold in this view describe where content lives (in-context vs cold store), "
            "not a settable tier"
        )
    else:
        # summarize-request with a configured backend: the adapter seam exists
        # but apply_action is only real once a backend implements it.
        result = backend.apply_action(action, ContextSegment(**seg), {"new_budget": new_budget})
        if result is None:
            payload = {
                "available": False,
                "session": session,
                "action": action,
                "target": target,
                "reason": "summarizer backend did not execute the request (adapter returned no result)",
            }
            return ctx.respond(payload, receipts, budget)
        payload = {
            "available": True,
            "allowed": True,
            "session": session,
            "action": action,
            "target": target,
            "backend_result": result,
            "decision_receipt": {
                "session": session,
                "action": action,
                "target": target,
                "policy_check": "PASS",
            },
        }
        return ctx.respond(payload, receipts, budget)

    payload = {
        "available": False,
        "session": session,
        "action": action,
        "target": target,
        "reason": reason,
    }
    return ctx.respond(payload, receipts, budget)
