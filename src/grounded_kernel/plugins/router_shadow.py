"""Router shadow plugin: shadow-mode logging for 2-bit BitReuse verb predictions.

Predicts which verb a prompt should call alongside live model traffic and logs
the prediction next to what the model actually executed.

Pure logging: the router's prediction NEVER influences control flow, retries,
messages, or driver execution. Any failure in the router or logging path is
silently ignored so live episodes are never affected.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..receipts import parse_tool_json, run_command

_DEFAULT_ROUTER = "/home/feanor/Projects/memoria/target/release/router_predict"
_DEFAULT_LOG = "~/.gkh/router_shadow_log.jsonl"

_MANIFEST = {
    "name": "router_shadow",
    "purpose": "shadow-mode logging for BitReuse verb router predictions against live traffic",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS: dict[str, str] = {}


def _router_bin() -> Path:
    env_path = os.environ.get("GKH_ROUTER_PREDICT_BIN") or os.environ.get("GKH_ROUTER_BIN")
    if env_path:
        return Path(env_path).expanduser()
    p = Path(_DEFAULT_ROUTER).expanduser()
    if p.exists():
        return p
    debug_p = Path("/home/feanor/Projects/memoria/target/debug/router_predict").expanduser()
    if debug_p.exists():
        return debug_p
    return p


def _log_path(override: str | None = None) -> Path:
    if override:
        return Path(override).expanduser()
    return Path(os.environ.get("GKH_ROUTER_SHADOW_LOG", _DEFAULT_LOG)).expanduser()


def extract_verb(code: str) -> str | None:
    """Extract verb from code using the exact phase38 convention:
    response.split("k.").nth(1).unwrap_or("read").split('(').next()
    """
    if not code or "k." not in code:
        return None
    try:
        parts = code.split("k.", 1)
        if len(parts) < 2:
            return None
        verb = parts[1].split("(", 1)[0].strip()
        return verb if verb else None
    except Exception:
        return None


def log_shadow_prediction(
    ctx: Any,
    prompt: str,
    actual_verb: str,
    log_path: str | None = None,
) -> dict | None:
    """Run shadow-mode verb router prediction and append JSONL receipt.

    Never raises into the caller. If binary is missing or prediction fails,
    returns silently.
    """
    try:
        bin_path = _router_bin()
        if not bin_path.exists():
            return None

        receipts: list = []
        argv = [str(bin_path), "--prompt", prompt]

        if hasattr(type(ctx), "_run"):
            receipt = ctx._run(argv, receipts)
        elif hasattr(type(ctx), "run"):
            receipt = ctx.run(argv, receipts)
        else:
            receipt = run_command(argv)

        if receipt is None or getattr(receipt, "returncode", -1) != 0:
            return None

        stdout = getattr(receipt, "stdout", "")
        parsed = parse_tool_json(stdout)
        if not isinstance(parsed, dict):
            return None

        predicted_verb = parsed.get("verb")
        confidence = parsed.get("confidence")

        if not predicted_verb or confidence is None:
            return None

        match = bool(predicted_verb == actual_verb)
        prompt_hash = hashlib.sha256(prompt.encode("utf-8", errors="replace")).hexdigest()[:16]

        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "prompt_hash": prompt_hash,
            "predicted_verb": str(predicted_verb),
            "confidence": float(confidence),
            "actual_verb": str(actual_verb),
            "match": match,
        }

        target_file = _log_path(log_path)
        target_file.parent.mkdir(parents=True, exist_ok=True)
        with open(target_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

        return entry
    except Exception:
        return None
