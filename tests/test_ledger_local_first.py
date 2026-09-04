import json
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.kernel import connect
from grounded_kernel.ledger import _compute_entry_hash, ledger_verify


def make_valid_entry(session_id: str, sequence: int, prev_hash: str) -> dict:
    entry = {
        "session_id": session_id,
        "sequence": sequence,
        "timestamp": "2026-09-04T00:00:00+00:00",
        "kind": "test",
        "verdict": "PASS",
        "payload": {"ok": True},
        "receipt_hashes": [],
        "prev_hash": prev_hash,
    }
    entry["entry_hash"] = _compute_entry_hash(entry)
    return entry


class TestLedgerLocalFirst(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kernel = connect(None, cwd=str(self.root), atheneum_db=str(self.root / "missing.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def write_journal(self, session_id: str, entries: list[dict]) -> None:
        journal = self.root / ".gkh" / "ledger"
        journal.mkdir(parents=True)
        (journal / f"{session_id}.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in entries),
            encoding="utf-8",
        )

    def test_valid_local_journal_verifies_without_atheneum(self):
        self.write_journal("s1", [make_valid_entry("s1", 0, "0" * 64)])

        response = ledger_verify(self.kernel, "s1")

        self.assertEqual(response.payload["verdict"], "PASS")
        self.assertEqual(response.payload["entries"], 1)

    def test_corrupt_local_journal_fails_loudly(self):
        journal = self.root / ".gkh" / "ledger"
        journal.mkdir(parents=True)
        (journal / "s1.jsonl").write_text("{not json}\n", encoding="utf-8")

        response = ledger_verify(self.kernel, "s1")

        self.assertEqual(response.payload["verdict"], "FAIL")
        self.assertIn("local journal is corrupt", response.payload["reason"])


if __name__ == "__main__":
    unittest.main()
