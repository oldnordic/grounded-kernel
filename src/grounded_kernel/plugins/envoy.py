"""Envoy plugin: messages, heartbeat, agent presence over the HTTP bus.

Envoy may not be running. That is a normal condition, not an exception:
every verb detects connection failure and returns an HONEST degraded
response — the plugin loads fine, and the verb reports "envoy unreachable
at <addr>" with the exact curl error preserved in provenance.commands.
Nothing here ever fakes success.

HTTP goes through curl via ctx.run so every call produces a real
CommandReceipt — same provenance-by-construction as the CLI-backed verbs.

Default addr is http://127.0.0.1:9876; override per handle with
k.plugin("envoy", addr=...) or via the GKH_ENVOY_ADDR env var. The agent
identity (envoy requires X-Agent-Id of a registered agent) comes from
config agent=..., then $GROUNDED_AGENT_ID, then "gkh".

Loaded lazily by the PluginManager on first verb invocation; see
plugins/__init__.py for the contract this module satisfies.
"""

from __future__ import annotations

import json
import os

from ..receipts import parse_tool_json

DEFAULT_ADDR = "http://127.0.0.1:9876"
DEFAULT_TIMEOUT = 15

_MANIFEST = {
    "name": "envoy",
    "purpose": "envoy coordination bus: messages, heartbeat, agent presence",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "send_message": "send_message(to, text, budget=300) — POST /messages as a direct message",
    "messages": "messages(since=None, limit=50, budget=400) — poll this agent's inbox (GET /messages)",
    "heartbeat": "heartbeat(status=None, budget=200) — POST /heartbeat for this agent",
    "agents": "agents(budget=400) — list registered agents (GET /agents)",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _addr(ctx) -> str:
    return (
        ctx.config.get("addr")
        or os.environ.get("GKH_ENVOY_ADDR")
        or DEFAULT_ADDR
    ).rstrip("/")


def _agent(ctx) -> str:
    return (
        ctx.config.get("agent")
        or os.environ.get("GROUNDED_AGENT_ID")
        or "gkh"
    )


def _http(ctx, method: str, path: str, receipts: list, body: dict | None = None):
    """One HTTP call through curl. Returns (http_status, parsed_json, receipt).

    http_status is None when curl itself failed (unreachable, timeout) —
    the receipt's stderr carries the exact connection error.
    """
    addr = _addr(ctx)
    argv = [
        "curl", "-sS",
        "--max-time", str(DEFAULT_TIMEOUT),
        "-w", "\n%{http_code}",
        "-X", method,
        "-H", "Content-Type: application/json",
        "-H", f"X-Agent-Id: {_agent(ctx)}",
    ]
    if body is not None:
        argv += ["--data", json.dumps(body)]
    argv.append(addr + path)
    receipt = ctx.run(argv, receipts, timeout=DEFAULT_TIMEOUT + 5)
    if receipt.returncode != 0:
        return None, None, receipt
    # The status line curl appended is not part of the receipt's meaning;
    # strip it from what we parse but leave the receipt itself untouched.
    cut = receipt.stdout.rfind("\n")
    status_text = receipt.stdout[cut + 1 :].strip()
    body_text = receipt.stdout[:cut]
    try:
        status = int(status_text)
    except ValueError:
        return None, None, receipt
    return status, parse_tool_json(body_text), receipt


def _degraded(ctx, receipts: list, receipt, budget: int, verb_payload: dict):
    payload = {
        "available": False,
        "error": f"envoy unreachable at {_addr(ctx)}",
        "detail": _tail(receipt.stderr),
        "note": "no envoy operation was performed. This is an honest "
        "degraded report, not a fake success and not an operation failure.",
    }
    payload.update(verb_payload)
    return ctx.respond(payload, receipts, budget)


def _http_error(ctx, receipts: list, status, parsed, budget: int, verb_payload: dict):
    payload = {
        "available": True,
        "ok": False,
        "http_status": status,
        "envoy_response": parsed,
        "note": "envoy answered but refused the request (e.g. 401 when the "
        "agent id is not registered). The refusal is reported as-is.",
    }
    payload.update(verb_payload)
    return ctx.respond(payload, receipts, budget)


def send_message(ctx, to: str, text: str, budget: int = 300):
    receipts: list = []
    body = {
        "type": "direct",
        "from": _agent(ctx),
        "to": to,
        "parts": [{"text": text}],
    }
    status, parsed, receipt = _http(ctx, "POST", "/messages", receipts, body)
    if status is None:
        return _degraded(ctx, receipts, receipt, budget, {"to": to})
    if not (200 <= status < 300):
        return _http_error(ctx, receipts, status, parsed, budget, {"to": to})
    payload = {
        "available": True,
        "ok": True,
        "from": _agent(ctx),
        "to": to,
        "sent": True,
        "envoy_response": parsed,
    }
    return ctx.respond(payload, receipts, budget)


def messages(ctx, since: int | None = None, limit: int = 50, budget: int = 400):
    receipts: list = []
    agent = _agent(ctx)
    path = f"/messages?to={agent}&limit={limit}"
    if since is not None:
        path += f"&since={since}"
    status, parsed, receipt = _http(ctx, "GET", path, receipts)
    if status is None:
        return _degraded(ctx, receipts, receipt, budget, {"agent": agent})
    if not (200 <= status < 300):
        return _http_error(ctx, receipts, status, parsed, budget, {"agent": agent})
    typed = []
    for m in (parsed or {}).get("messages", []):
        texts = [
            p["text"] for p in m.get("parts", []) if isinstance(p, dict) and "text" in p
        ]
        typed.append(
            {
                "message_id": m.get("message_id"),
                "type": m.get("type"),
                "from": m.get("from"),
                "to": m.get("to"),
                "timestamp": m.get("timestamp"),
                "text": "\n".join(texts),
            }
        )
    payload = {
        "available": True,
        "ok": True,
        "agent": agent,
        "count": len(typed),
        "latest_sequence": (parsed or {}).get("latest_sequence"),
        "messages": typed,
    }
    return ctx.respond(payload, receipts, budget)


def heartbeat(ctx, status: dict | None = None, budget: int = 200):
    receipts: list = []
    agent = _agent(ctx)
    body = {"agent_id": agent, "status": status or {}}
    http_status, parsed, receipt = _http(ctx, "POST", "/heartbeat", receipts, body)
    if http_status is None:
        return _degraded(ctx, receipts, receipt, budget, {"agent": agent})
    if not (200 <= http_status < 300):
        return _http_error(ctx, receipts, http_status, parsed, budget, {"agent": agent})
    payload = {
        "available": True,
        "ok": True,
        "agent": agent,
        "accepted": (parsed or {}).get("accepted"),
        "nudges": (parsed or {}).get("nudges", []),
    }
    return ctx.respond(payload, receipts, budget)


def agents(ctx, budget: int = 400):
    receipts: list = []
    status, parsed, receipt = _http(ctx, "GET", "/agents", receipts)
    if status is None:
        return _degraded(ctx, receipts, receipt, budget, {})
    if not (200 <= status < 300):
        return _http_error(ctx, receipts, status, parsed, budget, {})
    typed = [
        {
            "agent_id": a.get("agent_id"),
            "name": a.get("name"),
            "kind": a.get("kind"),
            "online": a.get("online"),
        }
        for a in (parsed or {}).get("agents", [])
    ]
    payload = {
        "available": True,
        "ok": True,
        "addr": _addr(ctx),
        "count": len(typed),
        "agents": typed,
    }
    return ctx.respond(payload, receipts, budget)
