"""Magellan plugin: compiler-grade code indexing, symbol graph, ICFG, blast radius.

Wraps the magellan CLI (binary on PATH; DB path comes from the kernel or config).
Loaded lazily by the PluginManager on first verb invocation.
"""

from __future__ import annotations

from pathlib import Path
from ..receipts import parse_tool_json

_MANIFEST = {
    "name": "magellan",
    "purpose": "magellan code index: compiler-grade symbol graph, ICFG callers/callees, blast radius",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "find": "find(symbol, path=None, budget=400) — symbol lookup across indexed AST",
    "refs": "refs(symbol, direction='in', symbol_id=None, path=None, budget=400) — callers/callees graph traversal",
    "navigate": "navigate(question, budget=400) — natural language query over call graph",
    "impact": "impact(symbol, depth=3, budget=400) — compute blast radius of symbol changes",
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
        "reason": f"no magellan DB available at {_db(ctx)}; {verb} is unavailable. "
        "Use core k.search/k.read or build a database with magellan watch.",
    }
    return ctx.respond(payload, receipts, budget)


def find(ctx, symbol: str, path: str | None = None, budget: int = 400):
    """Find symbols across the Magellan code index."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "find", receipts, budget)

    args = ["find", "--name", symbol, "--db", str(db), "--output", "json"]
    if path:
        args += ["--path", path]

    receipt = ctx.run(["magellan", *args], receipts)
    data = parse_tool_json(receipt.stdout)
    if data is None or receipt.returncode != 0:
        payload = {
            "symbol": symbol,
            "found": False,
            "error": "magellan find failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        matches = data.get("data", {}).get("matches", [])
        payload = {
            "symbol": symbol,
            "found": bool(matches),
            "match_count": len(matches),
            "matches": matches,
        }
    return ctx.respond(payload, receipts, budget)


def refs(
    ctx,
    symbol: str,
    direction: str = "in",
    symbol_id: str | None = None,
    path: str | None = None,
    budget: int = 400,
):
    """Query inbound (callers) or outbound (callees) references in Magellan graph."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "refs", receipts, budget)

    args = [
        "refs",
        "--name", symbol,
        "--direction", direction,
        "--db", str(db),
        "--output", "json",
    ]
    if symbol_id:
        args += ["--symbol-id", symbol_id]
    if path:
        args += ["--path", path]

    receipt = ctx.run(["magellan", *args], receipts)
    data = parse_tool_json(receipt.stdout)
    if data is None or receipt.returncode != 0:
        payload = {
            "symbol": symbol,
            "direction": direction,
            "found": False,
            "error": "magellan refs failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        references = data.get("data", {}).get("references", [])
        payload = {
            "symbol": symbol,
            "direction": direction,
            "found": bool(references),
            "reference_count": len(references),
            "references": references,
        }
    return ctx.respond(payload, receipts, budget)


def navigate(ctx, question: str, budget: int = 400):
    """NL packet over the call graph via magellan navigate."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "navigate", receipts, budget)

    receipt = ctx.run(["magellan", "navigate", question, "--db", str(db)], receipts)
    if receipt.returncode != 0:
        payload = {
            "question": question,
            "found": False,
            "error": "magellan navigate command failed",
            "guidance": "magellan navigate failed. Check query format or database integrity.",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "question": question,
            "found": True,
            "raw_output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)


def impact(ctx, symbol: str, depth: int = 3, budget: int = 400):
    """Blast radius calculation via magellan context impact / affected."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        return _unavailable(ctx, "impact", receipts, budget)

    sections: dict[str, list] = {}
    for sub in ("impact", "affected"):
        receipt = ctx.run(
            ["magellan", "context", sub, "--name", symbol, "--depth", str(depth), "--db", str(db), "--output", "json"],
            receipts,
        )
        data = parse_tool_json(receipt.stdout)
        records = (data or {}).get("data", {}).get("records", [])
        sections[sub] = [
            {
                "depth": r.get("depth"),
                "name": r.get("name"),
                "file": r.get("file"),
                "line": r.get("line"),
            }
            for r in records
        ]

    payload = {
        "symbol": symbol,
        "depth": depth,
        "impact": sections["impact"],
        "affected": sections["affected"],
        "impact_count": len(sections["impact"]),
        "affected_count": len(sections["affected"]),
        "files_touched": sorted(
            {r["file"] for r in sections["impact"] + sections["affected"] if r.get("file")}
        ),
    }
    return ctx.respond(payload, receipts, budget)
