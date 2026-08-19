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

    res = run_agent_loop(
        k,
        task_statement=task,
        max_turns=max_turns,
        session_id=child_session_id,
    )

    receipts = res.get("receipts", [])
    receipt_ids = []
    claims = []
    for r in receipts:
        r_id = _hash_receipt(r)
        receipt_ids.append(r_id)
        argv = r.argv if hasattr(r, "argv") else r.get("argv", [])
        cmd_str = " ".join(argv) if argv else "verification"
        claims.append(f"verification receipt: {cmd_str}")

    verdict = res.get("verdict", "INCONCLUSIVE")

    manifest = {
        "task": task,
        "session_id": child_session_id,
        "claims": claims,
        "receipt_ids": receipt_ids,
        "verdict": verdict,
    }

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
