"""Tests for the hash-chained verdict ledger."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from grounded_kernel import CommandReceipt, connect
from grounded_kernel.ledger import _hash_receipt, _ledger_key
from grounded_kernel.errors import KernelError

ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"
MAGELLAN_DB = Path.home() / ".magellan" / "magellan" / "magellan.db"

needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and MAGELLAN_DB.exists() and shutil.which("atheneum"),
    "atheneum CLI/DB or magellan DB missing"
)

class TestLedgerHashing(unittest.TestCase):
    def test_receipt_hashing_is_deterministic(self):
        r1 = CommandReceipt(
            argv=("git", "status"),
            cwd="/tmp",
            returncode=0,
            stdout="ok",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=42,
        )
        r2 = CommandReceipt(
            argv=("git", "status"),
            cwd="/tmp",
            returncode=0,
            stdout="ok",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=42,
        )
        # Should be identical hash for same exact data
        h1 = _hash_receipt(r1)
        h2 = _hash_receipt(r2)
        self.assertEqual(h1, h2)

        # Same data as dict
        h3 = _hash_receipt(r1.to_dict())
        self.assertEqual(h1, h3)

        # Different argv -> different hash
        r3 = CommandReceipt(
            argv=("git", "diff"),
            cwd="/tmp",
            returncode=0,
            stdout="ok",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=42,
        )
        self.assertNotEqual(h1, _hash_receipt(r3))


class TestLedgerVerification(unittest.TestCase):
    def setUp(self):
        # The atheneum CLI call is mocked in every test below, but the verbs
        # gate on atheneum DB existence before that call — so point the kernel
        # at a valid (header-correct) SQLite fixture in a temp dir. sqlite3
        # writes the header on first transaction; a bare connect/close leaves
        # a 0-byte file.
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.ath_db = Path(self.tmp_dir.name) / "atheneum.db"
        init_conn = sqlite3.connect(self.ath_db)
        init_conn.execute("CREATE TABLE _init (id INTEGER)")
        init_conn.close()
        self.k = connect(
            str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
            cwd=".",
            atheneum_db=str(self.ath_db),
        )
        self.session_id = "test_sess_123"
        self.mock_chain = [
            {
                "session_id": self.session_id,
                "sequence": 0,
                "timestamp": "2026-01-01T00:00:00+00:00",
                "kind": "claim",
                "verdict": None,
                "payload": {"msg": "hello"},
                "receipt_hashes": [],
                "prev_hash": "0" * 64,
                "entry_hash": "dummy_hash_0" # will be replaced below
            },
            {
                "session_id": self.session_id,
                "sequence": 1,
                "timestamp": "2026-01-01T00:01:00+00:00",
                "kind": "verdict",
                "verdict": "PASS",
                "payload": {"status": "ok"},
                "receipt_hashes": ["some_hash"],
                "prev_hash": "dummy_hash_0",
                "entry_hash": "dummy_hash_1"
            },
            {
                "session_id": self.session_id,
                "sequence": 2,
                "timestamp": "2026-01-01T00:02:00+00:00",
                "kind": "decision",
                "verdict": None,
                "payload": {"msg": "end"},
                "receipt_hashes": [],
                "prev_hash": "dummy_hash_1",
                "entry_hash": "dummy_hash_2"
            }
        ]
        # properly calculate hashes
        from grounded_kernel.ledger import _compute_entry_hash
        self.mock_chain[0]["entry_hash"] = _compute_entry_hash(self.mock_chain[0])
        self.mock_chain[1]["prev_hash"] = self.mock_chain[0]["entry_hash"]
        self.mock_chain[1]["entry_hash"] = _compute_entry_hash(self.mock_chain[1])
        self.mock_chain[2]["prev_hash"] = self.mock_chain[1]["entry_hash"]
        self.mock_chain[2]["entry_hash"] = _compute_entry_hash(self.mock_chain[2])

    def tearDown(self):
        self.tmp_dir.cleanup()

    def mock_fetch(self, chain):
        return CommandReceipt(
            argv=("atheneum", "memory-get"),
            cwd="/tmp",
            returncode=0,
            stdout=json.dumps({"items": [{"data": {"content": json.dumps(chain)}}]}),
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=10,
        )

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_verify_passes_on_valid_chain(self, mock_run):
        mock_run.return_value = self.mock_fetch(self.mock_chain)
        r = self.k.ledger_verify(self.session_id)
        self.assertEqual(r["verdict"], "PASS")

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_tamper_payload_fails(self, mock_run):
        chain = [dict(c) for c in self.mock_chain]
        chain[1]["payload"]["status"] = "hacked"
        mock_run.return_value = self.mock_fetch(chain)
        
        r = self.k.ledger_verify(self.session_id)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("hash mismatch", r["reason"])
        self.assertIn("index 1", r["reason"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_sequence_gap_fails(self, mock_run):
        chain = [dict(c) for c in self.mock_chain]
        chain[1]["sequence"] = 2
        mock_run.return_value = self.mock_fetch(chain)
        
        r = self.k.ledger_verify(self.session_id)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("sequence gap", r["reason"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_broken_prev_hash_fails(self, mock_run):
        chain = [dict(c) for c in self.mock_chain]
        chain[2]["prev_hash"] = "0" * 64
        mock_run.return_value = self.mock_fetch(chain)
        
        r = self.k.ledger_verify(self.session_id)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("broken prev_hash", r["reason"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_unknown_session_inconclusive(self, mock_run):
        mock_run.return_value = CommandReceipt(
            argv=("atheneum", "memory-get"),
            cwd="/tmp",
            returncode=0,
            stdout="{}",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=10,
        )
        
        r = self.k.ledger_verify(self.session_id)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        self.assertIn("empty session chain", r["reason"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_atheneum_unavailable_no_crash(self, mock_run):
        mock_run.side_effect = KernelError("Missing CLI")
        old_db = self.k._atheneum_db
        try:
            self.k._atheneum_db = Path("/tmp/definitely_not_a_real_db_12345.db")
            r = self.k.ledger_verify(self.session_id)
            self.assertFalse(r["available"])
            self.assertIn("no atheneum DB", r["reason"])
        finally:
            self.k._atheneum_db = old_db


@needs_atheneum_db
class TestLedgerE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect(str(MAGELLAN_DB), cwd=".")
        import time
        cls.session_id = f"test_e2e_{int(time.time() * 1000)}"
        
    def test_append_and_verify_e2e(self):
        # 1. Append first entry
        r1 = self.k.ledger_append(
            self.session_id, "claim", None, {"x": 1}, []
        )
        self.assertTrue(r1["appended"])
        self.assertEqual(r1["sequence"], 0)
        
        # 2. Append second entry
        r2 = self.k.ledger_append(
            self.session_id, "verdict", "PASS", {"x": 2}, []
        )
        self.assertTrue(r2["appended"])
        self.assertEqual(r2["sequence"], 1)

        # 3. Append third entry
        r3 = self.k.ledger_append(
            self.session_id, "decision", None, {"x": 3}, []
        )
        self.assertTrue(r3["appended"])
        self.assertEqual(r3["sequence"], 2)

        # Verify chain
        r_verify = self.k.ledger_verify(self.session_id)
        self.assertEqual(r_verify["verdict"], "PASS")
        self.assertEqual(r_verify["entries"], 3)

    def test_large_payload_digested_not_crashed(self):
        # Regression: a multi-turn agent-loop history in argv hit the OS E2BIG
        # limit and killed completed runs. Large payloads must be digested into
        # the chain, journaled locally in full, and still verify.
        import time
        sid = f"test_e2e_large_{int(time.time() * 1000)}"
        big = {"messages": [{"role": "user", "content": "x" * 100_000}]}
        r = self.k.ledger_append(sid, "agent_loop", "PASS", big, [])
        self.assertTrue(r["appended"])
        r_verify = self.k.ledger_verify(sid)
        self.assertEqual(r_verify["verdict"], "PASS")
        journal = Path(".gkh") / "ledger" / f"{sid}.jsonl"
        self.assertTrue(journal.exists())
        line = json.loads(journal.read_text().strip())
        self.assertEqual(line["payload_full"], big)
        self.assertIn("_digest", line["payload"])

if __name__ == "__main__":
    unittest.main()
