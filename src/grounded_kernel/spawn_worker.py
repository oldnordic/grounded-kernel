"""Worker process for spawned subagents."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .driver import run_agent_loop
from .kernel import connect
from .ledger import _hash_receipt


def main():
    if len(sys.argv) < 5:
        sys.exit(1)
    task = sys.argv[1]
    manifest_path = Path(sys.argv[2])
    child_session_id = sys.argv[3]
    max_turns = int(sys.argv[4])

    project = os.environ.get("GKH_PROJECT")
    if not project:
        if "-spawn-" in child_session_id:
            project = child_session_id.split("-spawn-")[0]
        else:
            project = "magellan"

    k = connect(project, cwd=os.getcwd())

    # Open scoped subthread in ContextGraph
    k.open_thread(child_session_id, f"Subtask: {task}")

    res = run_agent_loop(
        k,
        task_statement=task,
        max_turns=max_turns,
        session_id=child_session_id,
    )

    receipts = res.get("receipts", [])
    receipt_ids = []
    claims = []
    for idx, r in enumerate(receipts):
        r_id = _hash_receipt(r)
        receipt_ids.append(r_id)
        argv = getattr(r, "argv", [])
        if isinstance(r, dict):
            argv = r.get("argv", [])
            ret_code = r.get("returncode", r.get("exit_code", 0))
        else:
            ret_code = getattr(r, "returncode", getattr(r, "exit_code", 0))
        cmd_str = " ".join(argv) if argv else "verification"
        claims.append(f"verification receipt: {cmd_str}")
        # Record into context graph subthread
        node_id = f"node_{child_session_id}_{idx}"
        try:
            k.context_graph.add_node(
                node_id,
                kind="receipt",
                label=cmd_str,
                payload={"exit_code": ret_code, "argv": list(argv), "receipt_id": r_id},
                thread_id=child_session_id,
            )
        except Exception:
            pass


    verdict = res.get("verdict", "INCONCLUSIVE")
    k.context_graph.close_thread(child_session_id, f"Subtask result: {verdict}")
    subthread_data = k.context_graph.export_subthread(child_session_id)

    manifest = {
        "task": task,
        "session_id": child_session_id,
        "claims": claims,
        "receipt_ids": receipt_ids,
        "verdict": verdict,
        "context_subthread": subthread_data,
    }

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

