"""Splice plugin: span-safe refactoring, graph-backed patching, rename.

Wraps the splice CLI. Loaded lazily on first invocation.
"""

from __future__ import annotations

from pathlib import Path
from ..receipts import parse_tool_json

_MANIFEST = {
    "name": "splice",
    "purpose": "splice span-safe refactoring: graph-backed patching, rename, code suggestions",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "patch": "patch(file, symbol, patch_file, dry_run=True, budget=400) — span-safe graph patch",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _db(ctx) -> Path | None:
    config_db = ctx.config.get("db")
    if config_db:
        return Path(config_db).expanduser()
    return getattr(ctx.kernel, "_db", None)


def patch(ctx, file: str, symbol: str, patch_file: str, dry_run: bool = True, budget: int = 400):
    """Execute span-safe patch via splice."""
    receipts: list = []
    db = _db(ctx)
    if db is None or not db.exists():
        payload = {
            "available": False,
            "reason": f"no database available at {db}; splice is unavailable.",
        }
        return ctx.respond(payload, receipts, budget)

    args = ["splice", "patch", "--db", str(db), "--file", file, "--symbol", symbol, "--with", patch_file]
    if dry_run:
        args.append("--dry-run")

    receipt = ctx.run(args, receipts)
    if receipt.returncode != 0:
        payload = {
            "file": file,
            "symbol": symbol,
            "patched": False,
            "error": "splice patch failed",
            "stderr_tail": _tail(receipt.stderr),
        }
    else:
        payload = {
            "file": file,
            "symbol": symbol,
            "patched": True,
            "output": receipt.stdout.strip(),
        }
    return ctx.respond(payload, receipts, budget)
