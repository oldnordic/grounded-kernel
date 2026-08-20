"""llmgrep plugin: structural and semantic code search.

Wraps the llmgrep CLI. Loaded lazily on first invocation.
"""

from __future__ import annotations

from pathlib import Path
from ..receipts import parse_tool_json

_MANIFEST = {
    "name": "llmgrep",
    "purpose": "llmgrep structural & semantic search: symbol references, facts, concepts",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "search": "search(query, mode='symbols', budget=400) — structural/semantic search over code index",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _db(ctx) -> Path | None:
    config_db = ctx.config.get("db")
    if config_db:
        return Path(config_db).expanduser()
    return getattr(ctx.kernel, "_db", None)


def search(ctx, query: str, mode: str = "symbols", budget: int = 400):
    """Run llmgrep query across the database."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        payload = {
            "available": False,
            "reason": f"no database available at {db}; llmgrep is unavailable.",
        }
        return ctx.respond(payload, receipts, budget)

    receipt = ctx.run(["llmgrep", "--db", str(db), "search", "--query", query, "--mode", mode], receipts)
    if receipt.returncode != 0:
        payload = {
            "query": query,
            "found": False,
            "error": "llmgrep search failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "query": query,
            "found": bool(receipt.stdout.strip()),
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)
