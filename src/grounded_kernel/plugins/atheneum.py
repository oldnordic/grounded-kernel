"""Atheneum plugin: decision threads, task kanban, session digests.

Wraps the atheneum CLI (binary on PATH; DB path comes from the kernel).
NEVER raw sqlite3 — the CLI is the supported interface (AGENTS.md).
Core keeps recall/record; the deeper atheneum surface lives here.

Loaded lazily by the PluginManager on first verb invocation; see
plugins/__init__.py for the contract this module satisfies.
"""

from __future__ import annotations

from ..receipts import parse_tool_json

_MANIFEST = {
    "name": "atheneum",
    "purpose": "atheneum memory graph: decision threads, task kanban, session digests",
}


def manifest() -> dict:
    return dict(_MANIFEST)


VERBS = {
    "thread": "thread(query, depth=3, budget=400) — walk a decision chain (caused_by/led_to), typed subgraphs",
    "tasks": "tasks(status=None, budget=300) — task kanban list, typed payloads",
    "task_done": "task_done(task_id, budget=200) — mark a task DONE",
    "digest": "digest(tokens=500, budget=400) — bounded session bootstrap digest",
}


def _tail(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]


def _db(ctx):
    return ctx.kernel._atheneum_db


def _unavailable(ctx, verb: str, receipts: list, budget: int):
    payload = {
        "available": False,
        "reason": f"no atheneum DB at {_db(ctx)}; {verb} is unavailable. "
        "Nothing was returned — do not treat this as an empty result.",
    }
    return ctx.respond(payload, receipts, budget)


def _cli_error(ctx, receipts: list, receipt, budget: int, extra: dict | None = None):
    payload = {
        "available": True,
        "error": "atheneum CLI failed or returned no JSON",
        "returncode": receipt.returncode,
        "timed_out": receipt.timed_out,
        "stderr_tail": _tail(receipt.stderr),
    }
    if extra:
        payload.update(extra)
    return ctx.respond(payload, receipts, budget)


def thread(ctx, query: str, depth: int = 3, budget: int = 400):
    receipts: list = []
    if not _db(ctx).exists():
        return _unavailable(ctx, "thread", receipts, budget)
    receipt = ctx.run(
        [
            "atheneum", "thread", str(_db(ctx)), query,
            "--tokens", str(budget),
            "--depth", str(depth),
            "--json",
        ],
        receipts,
    )
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _cli_error(ctx, receipts, receipt, budget, {"query": query})
    subgraphs = []
    for sg in parsed.get("subgraphs", []):
        entry = sg.get("entry") or {}
        entities = sg.get("entities") or []
        edges = sg.get("edges") or []
        subgraphs.append(
            {
                "entry": {
                    "id": entry.get("id"),
                    "name": entry.get("name"),
                    "kind": entry.get("kind"),
                },
                "entity_count": len(entities),
                "edge_count": len(edges),
                # Passed through unmodified when present: atheneum's
                # subgraph JSON is the source of truth for these keys.
                "entities": entities,
                "edges": edges,
            }
        )
    payload = {
        "available": True,
        "query": query,
        "depth": parsed.get("depth", depth),
        "subgraphs": subgraphs,
        "subgraph_count": len(subgraphs),
        "note": "empty entities/edges means the chain walk found no linked "
        "neighbors — an observation about the graph, not a skipped step.",
    }
    return ctx.respond(payload, receipts, budget)


def tasks(ctx, status: str | None = None, budget: int = 300):
    receipts: list = []
    if not _db(ctx).exists():
        return _unavailable(ctx, "tasks", receipts, budget)
    argv = ["atheneum", "task-list", str(_db(ctx))]
    if status:
        argv += ["--status", status]
    receipt = ctx.run(argv, receipts)
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _cli_error(ctx, receipts, receipt, budget)
    typed = []
    for t in parsed.get("tasks", []):
        data = t.get("data") or {}
        typed.append(
            {
                "id": t.get("id"),
                "title": data.get("title") or t.get("name"),
                "status": data.get("status"),
                "project": data.get("project_id"),
                "created_at": data.get("created_at"),
            }
        )
    payload = {
        "available": True,
        "status_filter": status,
        "count": parsed.get("count", len(typed)),
        "tasks": typed,
    }
    return ctx.respond(payload, receipts, budget)


def task_done(ctx, task_id, budget: int = 200):
    receipts: list = []
    if not _db(ctx).exists():
        return _unavailable(ctx, "task_done", receipts, budget)
    receipt = ctx.run(
        ["atheneum", "task-done", str(_db(ctx)), str(task_id)], receipts
    )
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _cli_error(ctx, receipts, receipt, budget, {"task_id": task_id})
    payload = {
        "available": True,
        "task_id": parsed.get("task_id", task_id),
        "status": parsed.get("status"),
        "done": parsed.get("status") == "DONE",
    }
    return ctx.respond(payload, receipts, budget)


def digest(ctx, tokens: int = 500, budget: int = 400):
    receipts: list = []
    if not _db(ctx).exists():
        return _unavailable(ctx, "digest", receipts, budget)
    receipt = ctx.run(
        ["atheneum", "session-digest", str(_db(ctx)),
         "--tokens", str(tokens), "--json"],
        receipts,
    )
    parsed = parse_tool_json(receipt.stdout)
    if parsed is None or receipt.returncode != 0:
        return _cli_error(ctx, receipts, receipt, budget)
    payload = {
        "available": True,
        "project": parsed.get("project"),
        "fell_back_to_all_projects": parsed.get("fell_back_to_all_projects"),
        "open_tasks": [
            {"title": t.get("title"), "status": t.get("status")}
            for t in parsed.get("open_tasks", [])
        ],
        "sessions": [
            {
                "short_id": s.get("short_id"),
                "tool": s.get("tool"),
                "project": s.get("project"),
                "started_at": s.get("started_at"),
                "git_branch": s.get("git_branch"),
                "decisions": s.get("decisions"),
                "discoveries": s.get("discoveries"),
            }
            for s in parsed.get("sessions", [])
        ],
        "project_memory_keys": [
            {"key": m.get("key"), "confidence": m.get("confidence")}
            for m in parsed.get("project_memory", [])
        ],
        "thread_anchors": parsed.get("thread_anchors", []),
    }
    return ctx.respond(payload, receipts, budget)
