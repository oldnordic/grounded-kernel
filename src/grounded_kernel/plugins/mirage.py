"""Mirage plugin: CFG, execution paths, dominance, hotspots, cycles.

Wraps the mirage CLI. Loaded lazily on first invocation.
"""

from __future__ import annotations

from pathlib import Path
from ..receipts import parse_tool_json

_MANIFEST = {
    "name": "mirage",
    "purpose": "mirage control flow graph: paths, dominance, loops, hotspots, blast zones",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "cfg": "cfg(function, budget=400) — extract control flow graph for function",
    "paths": "paths(function, budget=400) — enumerate execution paths through function",
    "hotspots": "hotspots(budget=400) — compute graph hotspots and complexity hubs",
    "cycles": "cycles(budget=400) — detect recursive cycles in graph",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _db(ctx) -> Path | None:
    config_db = ctx.config.get("db")
    if config_db:
        return Path(config_db).expanduser()
    return getattr(ctx.kernel, "_db", None)


def _unavailable(ctx, verb: str, receipts: list, budget: int):
    payload = {
        "available": False,
        "reason": f"no database available at {_db(ctx)}; {verb} is unavailable.",
    }
    return ctx.respond(payload, receipts, budget)


def cfg(ctx, function: str, budget: int = 400):
    """Extract control flow graph for function."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "cfg", receipts, budget)

    receipt = ctx.run(["mirage", "--db", str(db), "cfg", "--function", function], receipts)
    if receipt.returncode != 0:
        payload = {
            "function": function,
            "found": False,
            "error": "mirage cfg failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "function": function,
            "found": True,
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)


def paths(ctx, function: str, budget: int = 400):
    """Enumerate execution paths through function."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "paths", receipts, budget)

    receipt = ctx.run(["mirage", "--db", str(db), "paths", "--function", function], receipts)
    if receipt.returncode != 0:
        payload = {
            "function": function,
            "found": False,
            "error": "mirage paths failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "function": function,
            "found": True,
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)


def hotspots(ctx, budget: int = 400):
    """Compute graph hotspots and complexity hubs."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "hotspots", receipts, budget)

    receipt = ctx.run(["mirage", "--db", str(db), "hotspots"], receipts)
    if receipt.returncode != 0:
        payload = {
            "found": False,
            "error": "mirage hotspots failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "found": True,
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)


def cycles(ctx, budget: int = 400):
    """Detect recursive cycles in graph."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "cycles", receipts, budget)

    receipt = ctx.run(["mirage", "--db", str(db), "cycles"], receipts)
    if receipt.returncode != 0:
        payload = {
            "found": False,
            "error": "mirage cycles failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "found": True,
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)
