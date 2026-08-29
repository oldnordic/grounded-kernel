"""Memoria plugin: certified bridge verbs (Phase XXXV).

Wraps the phase35_bridge binary from the memoria repo. The bridge is the
certified surface: calc answers are either Exact (certified) or an honest
Abstain; memorize is cortex-gated so only certified claims persist;
recollect enforces a 0.80 score floor and abstains below it. Domain
outcomes arrive as exit-0 JSON; nonzero exit, missing binary, or
unparseable/misshapen output are reported as honest unavailability —
never raised into the driver, never dressed up as a domain result.

Loaded lazily by the PluginManager on first verb invocation; see
plugins/__init__.py for the contract this module satisfies.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from ..receipts import parse_tool_json

_DEFAULT_BRIDGE = "/home/feanor/Projects/memoria/target/release/phase35_bridge"
_DEFAULT_STORE = "~/.gkh/memoria_store.json"

# The bridge enforces this floor itself; it is repeated here so the payload
# states the criterion the hit was judged against.
RECOLLECT_FLOOR = 0.80

_MANIFEST = {
    "name": "memoria",
    "purpose": "memoria certified bridge: exact arithmetic, cortex-gated memory, floor-gated recall",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "calc": "calc(expression, budget=400) — certified exact answer or honest abstain (stateless)",
    "memorize": "memorize(claim, budget=300) — cortex-gated admission into the persistent store",
    "recollect": "recollect(query, budget=300) — recall with 0.80 score floor; abstains below it",
    "solve": "solve(equation, budget=300) — symbolic linear equation solver with Cortex certification (stateless)",
    "check_invariants": "check_invariants(trace, budget=300) — validate Rust borrow & C++ RAII traces with Cortex validator (stateless)",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _bridge() -> Path:
    return Path(os.environ.get("GKH_MEMORIA_BRIDGE", _DEFAULT_BRIDGE)).expanduser()


def _store() -> Path:
    return Path(os.environ.get("GKH_MEMORIA_STORE", _DEFAULT_STORE)).expanduser()


def _api_url() -> str | None:
    api = os.environ.get("GKH_MEMORIA_API")
    return api.rstrip("/") if api else None


def _http_post(endpoint: str, body: dict, timeout: float = 2.0) -> dict | None:
    base = _api_url()
    if not base:
        return None
    url = f"{base}{endpoint}"
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "GKH-Memoria-Plugin/0.2.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
    except Exception:
        return None
    return None


def _unavailable(ctx, verb: str, receipts: list, budget: int):
    api = _api_url()
    if api:
        reason = (
            f"no reachable HTTP server at {api} and no phase35_bridge binary at {_bridge()}; {verb} is "
            "unavailable. Nothing was returned — do not treat this as an abstain or an empty result."
        )
    else:
        reason = (
            f"no phase35_bridge binary at {_bridge()}; {verb} is "
            "unavailable. Nothing was returned — do not treat this as an abstain or an empty result."
        )
    payload = {
        "available": False,
        "reason": reason,
    }
    return ctx.respond(payload, receipts, budget)


def _bridge_error(ctx, receipts: list, receipt, budget: int, extra: dict | None = None):
    payload = {
        "available": False,
        "error": "phase35_bridge failed or returned no JSON — this is a "
        "bridge failure, not a domain abstain",
        "returncode": receipt.returncode,
        "timed_out": receipt.timed_out,
        "stderr_tail": _tail(receipt.stderr),
    }
    if extra:
        payload.update(extra)
    return ctx.respond(payload, receipts, budget)


def _bad_shape(ctx, receipts: list, budget: int, verb: str, parsed):
    payload = {
        "available": False,
        "error": f"phase35_bridge {verb} returned JSON in an unexpected "
        "shape; refusing to guess at its meaning",
        "parsed_keys": sorted(parsed) if isinstance(parsed, dict) else None,
    }
    return ctx.respond(payload, receipts, budget)


def calc(ctx, expression: str, budget: int = 400):
    receipts: list = []

    # 1. HTTP transport if configured
    http_resp = _http_post("/v1/calc", {"expression": expression})
    if http_resp is not None and isinstance(http_resp, dict) and "answer" in http_resp:
        answer = http_resp.get("answer")
        if isinstance(answer, dict) and ({"Exact", "Abstain"} & set(answer)):
            if "Exact" in answer:
                payload = {
                    "available": True,
                    "expression": expression,
                    "certified": True,
                    "abstained": False,
                    "answer": answer["Exact"],
                }
            else:
                payload = {
                    "available": True,
                    "expression": expression,
                    "certified": False,
                    "abstained": True,
                    "reason": answer["Abstain"],
                }
            return ctx.respond(payload, receipts, budget)

    # 2. Subprocess fallback
    if not _bridge().exists():
        return _unavailable(ctx, "calc", receipts, budget)
    receipt = ctx.run([str(_bridge()), "calc", expression], receipts)
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _bridge_error(ctx, receipts, receipt, budget, {"expression": expression})
    answer = parsed.get("answer") if isinstance(parsed, dict) else None
    if not isinstance(answer, dict) or not ({"Exact", "Abstain"} & set(answer)):
        return _bad_shape(ctx, receipts, budget, "calc", parsed)
    if "Exact" in answer:
        payload = {
            "available": True,
            "expression": expression,
            "certified": True,
            "abstained": False,
            "answer": answer["Exact"],
        }
    else:
        payload = {
            "available": True,
            "expression": expression,
            "certified": False,
            "abstained": True,
            "reason": answer["Abstain"],
        }
    return ctx.respond(payload, receipts, budget)


def memorize(ctx, claim: str, budget: int = 300):
    receipts: list = []
    store = _store()
    store.parent.mkdir(parents=True, exist_ok=True)

    # 1. HTTP transport if configured
    http_resp = _http_post("/v1/memorize", {"content": claim, "store": str(store)})
    if http_resp is not None and isinstance(http_resp, dict) and "admitted" in http_resp:
        admitted = http_resp.get("admitted")
        if isinstance(admitted, bool):
            payload = {
                "available": True,
                "claim": claim,
                "admitted": admitted,
                "reason": http_resp.get("reason"),
                "store": str(store),
            }
            return ctx.respond(payload, receipts, budget)

    # 2. Subprocess fallback
    if not _bridge().exists():
        return _unavailable(ctx, "memorize", receipts, budget)
    receipt = ctx.run(
        [str(_bridge()), "memorize", claim, "--store", str(store)], receipts
    )
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _bridge_error(ctx, receipts, receipt, budget, {"claim": claim})
    admitted = parsed.get("admitted") if isinstance(parsed, dict) else None
    if not isinstance(admitted, bool):
        return _bad_shape(ctx, receipts, budget, "memorize", parsed)
    payload = {
        "available": True,
        "claim": claim,
        "admitted": admitted,
        "reason": parsed.get("reason"),
        "store": str(store),
    }
    return ctx.respond(payload, receipts, budget)


def recollect(ctx, query: str, budget: int = 300):
    receipts: list = []
    store = _store()

    # 1. HTTP transport if configured
    http_resp = _http_post("/v1/recollect", {"query": query, "store": str(store)})
    if http_resp is not None and isinstance(http_resp, dict) and "hit" in http_resp and "score" in http_resp:
        hit = http_resp["hit"]
        score = http_resp["score"]
        if (hit is None or isinstance(hit, str)) and isinstance(score, (int, float)) and not isinstance(score, bool):
            floor_met = score >= RECOLLECT_FLOOR
            payload = {
                "available": True,
                "query": query,
                "hit": hit,
                "score": score,
                "floor": RECOLLECT_FLOOR,
                "floor_met": floor_met,
                "abstained": hit is None,
                "store": str(store),
            }
            return ctx.respond(payload, receipts, budget)

    # 2. Subprocess fallback
    if not _bridge().exists():
        return _unavailable(ctx, "recollect", receipts, budget)
    receipt = ctx.run(
        [str(_bridge()), "recollect", query, "--store", str(store)], receipts
    )
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _bridge_error(ctx, receipts, receipt, budget, {"query": query})
    if not isinstance(parsed, dict) or "hit" not in parsed or "score" not in parsed:
        return _bad_shape(ctx, receipts, budget, "recollect", parsed)
    hit = parsed["hit"]
    score = parsed["score"]
    if hit is not None and not isinstance(hit, str):
        return _bad_shape(ctx, receipts, budget, "recollect", parsed)
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return _bad_shape(ctx, receipts, budget, "recollect", parsed)
    floor_met = score >= RECOLLECT_FLOOR
    payload = {
        "available": True,
        "query": query,
        "hit": hit,
        "score": score,
        "floor": RECOLLECT_FLOOR,
        "floor_met": floor_met,
        "abstained": hit is None,
        "store": str(store),
    }
    return ctx.respond(payload, receipts, budget)


def solve(ctx, equation: str, budget: int = 300):
    receipts: list = []

    # 1. HTTP transport if configured
    http_resp = _http_post("/v1/solve", {"equation": equation, "var": "x"})
    if http_resp is not None and isinstance(http_resp, dict) and ({"solution", "error"} & set(http_resp)):
        if "solution" in http_resp:
            payload = {
                "available": True,
                "equation": equation,
                "solution": http_resp["solution"],
                "cortex_certified": http_resp.get("cortex_certified", False),
            }
        else:
            payload = {
                "available": True,
                "equation": equation,
                "error": http_resp["error"],
            }
        return ctx.respond(payload, receipts, budget)

    # 2. Subprocess fallback
    if not _bridge().exists():
        return _unavailable(ctx, "solve", receipts, budget)
    receipt = ctx.run([str(_bridge()), "solve", equation], receipts)
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _bridge_error(ctx, receipts, receipt, budget, {"equation": equation})
    if not isinstance(parsed, dict) or not ({"solution", "error"} & set(parsed)):
        return _bad_shape(ctx, receipts, budget, "solve", parsed)
    if "solution" in parsed:
        payload = {
            "available": True,
            "equation": equation,
            "solution": parsed["solution"],
            "cortex_certified": parsed.get("cortex_certified", False),
        }
    else:
        payload = {
            "available": True,
            "equation": equation,
            "error": parsed["error"],
        }
    return ctx.respond(payload, receipts, budget)


def check_invariants(ctx, trace: str | list | dict, budget: int = 300):
    receipts: list = []

    # 1. HTTP transport if configured
    trace_obj = trace
    if isinstance(trace, str):
        try:
            trace_obj = json.loads(trace)
        except Exception:
            trace_obj = trace
    http_resp = _http_post("/v1/check-invariants", {"trace": trace_obj})
    if http_resp is not None and isinstance(http_resp, dict) and "valid" in http_resp and isinstance(http_resp["valid"], bool):
        payload = {
            "available": True,
            "valid": http_resp["valid"],
            "violation": http_resp.get("violation"),
        }
        return ctx.respond(payload, receipts, budget)

    # 2. Subprocess fallback
    if not _bridge().exists():
        return _unavailable(ctx, "check_invariants", receipts, budget)
    if isinstance(trace, str):
        trace_str = trace
    else:
        trace_str = json.dumps(trace)
    receipt = ctx.run([str(_bridge()), "check-invariants", trace_str], receipts)
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _bridge_error(ctx, receipts, receipt, budget, {"trace": trace_str})
    if not isinstance(parsed, dict) or "valid" not in parsed or not isinstance(parsed["valid"], bool):
        return _bad_shape(ctx, receipts, budget, "check_invariants", parsed)
    payload = {
        "available": True,
        "valid": parsed["valid"],
        "violation": parsed.get("violation"),
    }
    return ctx.respond(payload, receipts, budget)

