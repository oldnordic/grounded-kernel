"""Tests for the spawn verb — budgeted subagents with rerun-receipt acceptance."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from grounded_kernel import (
    CommandReceipt,
    KernelError,
    Response,
    connect,
)
from grounded_kernel.kernel import VERBS
from grounded_kernel.ledger import _hash_receipt, _compute_entry_hash

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")
MAGELLAN_REPO = "/home/feanor/Projects/magellan"
ATHENEUM_DB = Path("/home/feanor/.atheneum/atheneum.db")

needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists(), f"unified magellan DB missing at {MAGELLAN_DB}"
)


class TestSpawnVerb(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.cwd = self.td.name
        self.k = connect("magellan", cwd=self.cwd)

    def tearDown(self):
        self.td.cleanup()

    def test_spawn_verb_in_verbs_dict(self):
        self.assertIn("spawn", VERBS)
        self.assertIn("k.spawn(task, budget=2000, max_turns=10, timeout_s=300)", VERBS["spawn"])
        self.assertIn("spawn", self.k.verbs)

    def test_spawn_happy_path_accepted(self):
        # Fixture worker that writes a valid receipt to child ledger and a valid manifest
        worker_code = """
import json, sys, os
from pathlib import Path
from grounded_kernel.ledger import _hash_receipt

task = sys.argv[1]
manifest_path = Path(sys.argv[2])
child_session_id = sys.argv[3]

# Create a deterministic real receipt that will rerun identically
receipt = {
    "argv": [sys.executable, "-c", "print('spawn_ok')"],
    "cwd": os.getcwd(),
    "returncode": 0,
    "stdout": "spawn_ok\\n",
    "stderr": "",
    "started_at": "2026-01-01T00:00:00+00:00",
    "duration_ms": 10,
    "timed_out": False,
}
r_hash = _hash_receipt(receipt)

# Write receipt to child ledger journal
ledger_dir = Path(".gkh/ledger")
ledger_dir.mkdir(parents=True, exist_ok=True)
journal_path = ledger_dir / f"{child_session_id}.jsonl"

entry = {
    "session_id": child_session_id,
    "sequence": 0,
    "timestamp": "2026-01-01T00:00:00+00:00",
    "kind": "agent_loop",
    "verdict": "PASS",
    "payload": {"task": task},
    "receipt_hashes": [r_hash],
    "prev_hash": "0" * 64,
    "receipts": [receipt],
}
with journal_path.open("w", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")

manifest = {
    "task": task,
    "session_id": child_session_id,
    "claims": ["task completed with verified stdout"],
    "receipt_ids": [r_hash],
    "verdict": "PASS",
}
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("verify math output", timeout_s=30)
        self.assertIsInstance(resp, Response)
        self.assertTrue(resp["accepted"])
        self.assertEqual(resp["receipts_reexecuted"], 1)
        self.assertTrue(resp["session_id"].startswith("magellan-spawn-"))

    def test_spawn_stub_manifest_rejected(self):
        # Stub manifest: claim with empty receipt_ids
        worker_code = """
import json, sys
from pathlib import Path

task = sys.argv[1]
manifest_path = Path(sys.argv[2])
child_session_id = sys.argv[3]

manifest = {
    "task": task,
    "session_id": child_session_id,
    "claims": ["I claim this is done but have no receipts"],
    "receipt_ids": [],
    "verdict": "PASS",
}
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("do work", timeout_s=30)
        self.assertFalse(resp["accepted"])
        reason = resp["reason"].lower()
        self.assertTrue("stub" in reason or "receipt" in reason)

    def test_spawn_failing_rerun_rejected(self):
        # Receipt claims stdout was "hello", but actual command prints "world"
        worker_code = """
import json, sys, os
from pathlib import Path
from grounded_kernel.ledger import _hash_receipt

task = sys.argv[1]
manifest_path = Path(sys.argv[2])
child_session_id = sys.argv[3]

receipt = {
    "argv": [sys.executable, "-c", "print('world')"],
    "cwd": os.getcwd(),
    "returncode": 0,
    "stdout": "hello\\n",
    "stderr": "",
    "started_at": "2026-01-01T00:00:00+00:00",
    "duration_ms": 10,
    "timed_out": False,
}
r_hash = _hash_receipt(receipt)

ledger_dir = Path(".gkh/ledger")
ledger_dir.mkdir(parents=True, exist_ok=True)
journal_path = ledger_dir / f"{child_session_id}.jsonl"

entry = {
    "session_id": child_session_id,
    "sequence": 0,
    "timestamp": "2026-01-01T00:00:00+00:00",
    "kind": "agent_loop",
    "verdict": "PASS",
    "payload": {"task": task},
    "receipt_hashes": [r_hash],
    "prev_hash": "0" * 64,
    "receipts": [receipt],
}
with journal_path.open("w", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")

manifest = {
    "task": task,
    "session_id": child_session_id,
    "claims": ["claimed hello but command prints world"],
    "receipt_ids": [r_hash],
    "verdict": "PASS",
}
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("check divergence", timeout_s=30)
        self.assertFalse(resp["accepted"])
        # Reason should name the failed receipt_id
        from grounded_kernel.ledger import _hash_receipt
        expected_hash = _hash_receipt({
            "argv": [sys.executable, "-c", "print('world')"],
            "cwd": self.cwd,
            "returncode": 0,
            "stdout": "hello\n",
            "stderr": "",
            "started_at": "2026-01-01T00:00:00+00:00",
            "duration_ms": 10,
            "timed_out": False,
        })
        self.assertIn(expected_hash, resp["reason"])

    def test_spawn_timeout_rejected(self):
        # Worker sleeps past timeout
        worker_code = """
import time
time.sleep(5)
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("long sleeping task", timeout_s=1)
        self.assertFalse(resp["accepted"])
        self.assertIn("budget-exhausted", resp["reason"])

    def test_spawn_malformed_json_rejected(self):
        worker_code = """
import sys
from pathlib import Path

manifest_path = Path(sys.argv[2])
manifest_path.write_text("NOT VALID JSON {{{", encoding="utf-8")
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("bad json task", timeout_s=30)
        self.assertFalse(resp["accepted"])

    def test_spawn_records_event_in_parent_ledger(self):
        worker_code = """
import json, sys, os
from pathlib import Path
from grounded_kernel.ledger import _hash_receipt

task = sys.argv[1]
manifest_path = Path(sys.argv[2])
child_session_id = sys.argv[3]

receipt = {
    "argv": [sys.executable, "-c", "print('ok')"],
    "cwd": os.getcwd(),
    "returncode": 0,
    "stdout": "ok\\n",
    "stderr": "",
    "started_at": "2026-01-01T00:00:00+00:00",
    "duration_ms": 10,
    "timed_out": False,
}
r_hash = _hash_receipt(receipt)

ledger_dir = Path(".gkh/ledger")
ledger_dir.mkdir(parents=True, exist_ok=True)
journal_path = ledger_dir / f"{child_session_id}.jsonl"

entry = {
    "session_id": child_session_id,
    "sequence": 0,
    "timestamp": "2026-01-01T00:00:00+00:00",
    "kind": "agent_loop",
    "verdict": "PASS",
    "payload": {"task": task},
    "receipt_hashes": [r_hash],
    "prev_hash": "0" * 64,
    "receipts": [receipt],
}
with journal_path.open("w", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")

manifest = {
    "task": task,
    "session_id": child_session_id,
    "claims": ["all good"],
    "receipt_ids": [r_hash],
    "verdict": "PASS",
}
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
"""
        k = connect("magellan", cwd=self.cwd, spawn_worker_cmd=[sys.executable, "-c", worker_code])
        resp = k.spawn("ledger recorded task", timeout_s=30)
        self.assertTrue(resp["accepted"])

        # Check parent ledger journal
        parent_journal = Path(self.cwd) / ".gkh" / "ledger" / f"{k._session_id}.jsonl"
        self.assertTrue(parent_journal.exists())
        lines = [json.loads(line) for line in parent_journal.read_text(encoding="utf-8").splitlines() if line.strip()]
        spawn_entries = [e for e in lines if e.get("kind") == "spawn"]
        self.assertEqual(len(spawn_entries), 1)
        entry = spawn_entries[0]
        self.assertEqual(entry["verdict"], "accepted")
        self.assertEqual(entry["payload"]["task"], "ledger recorded task")
        self.assertEqual(entry["payload"]["child_session_id"], resp["session_id"])
        self.assertEqual(entry["payload"]["verdict"], "accepted")

    def test_spawn_worker_main(self):
        from unittest.mock import patch
        from grounded_kernel import spawn_worker

        manifest_file = Path(self.cwd) / "manifest.json"
        child_sid = "magellan-spawn-12345678"

        dummy_receipt = CommandReceipt(
            argv=("git", "status"),
            cwd=self.cwd,
            returncode=0,
            stdout="clean",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=5,
        )

        mock_loop_result = {
            "status": "DONE",
            "verdict": "PASS",
            "accounting_error": None,
            "messages": [],
            "receipts": [dummy_receipt],
        }

        with patch("sys.argv", ["spawn_worker.py", "test task", str(manifest_file), child_sid, "5"]):
            with patch("grounded_kernel.spawn_worker.run_agent_loop", return_value=mock_loop_result):
                spawn_worker.main()

        self.assertTrue(manifest_file.exists())
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        self.assertEqual(manifest["task"], "test task")
        self.assertEqual(manifest["session_id"], child_sid)
        self.assertEqual(manifest["verdict"], "PASS")
        self.assertEqual(len(manifest["receipt_ids"]), 1)
        self.assertEqual(len(manifest["claims"]), 1)
        self.assertEqual(manifest["receipt_ids"][0], _hash_receipt(dummy_receipt))
        self.assertIn("context_subthread", manifest)
        self.assertEqual(manifest["context_subthread"]["thread_id"], child_sid)

    def test_spawn_subthread_merged_into_parent_context_graph(self):
        parent_k = connect("magellan", cwd=self.cwd)
        parent_k.open_thread("t-parent-main", "Parent Orchestrator")
        parent_k.context_graph.add_node("p-init", "action", "Parent initialization", thread_id="t-parent-main")

        child_sid = "magellan-spawn-subthread-test"
        subthread_data = {
            "thread_id": child_sid,
            "title": "Subtask: Subagent Worker Task",
            "status": "RESOLVED",
            "summary": "Subtask finished successfully",
            "invariants": [],
            "node_ids": ["child-node-1"],
            "nodes": [
                {
                    "node_id": "child-node-1",
                    "kind": "receipt",
                    "label": "git status",
                    "payload": {"exit_code": 0, "argv": ["git", "status"]},
                    "thread_id": child_sid,
                }
            ],
            "edges": [],
        }

        # Merge subthread as parent
        merged = parent_k.context_graph.merge_subthread(subthread_data, parent_thread_id="t-parent-main")
        self.assertEqual(merged.thread_id, child_sid)
        self.assertIn("child-node-1", parent_k.context_graph.nodes)

        # Context compilation reflects the merged subthread
        compiled = parent_k.compile_context()
        self.assertIn("Parent Orchestrator", compiled["compiled_context"])
        self.assertIn("Subtask: Subagent Worker Task", compiled["compiled_context"])


if __name__ == "__main__":
    unittest.main()


