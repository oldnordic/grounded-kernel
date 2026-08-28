"""Regression tests: GKH-private thread archives live in a GKH-owned DB.

Honesty remediation phase H3: kernel verbs (close_thread / recall_thread /
inspect_node / spawn-reject archival) and the dream pass defaulted their
archive path to atheneum's memory DB, opening it with raw sqlite3 and even
creating GKH-private tables inside it — violating the repo rule that
atheneum's DB is only ever touched through the atheneum CLI. The default is
now `<cwd>/.gkh/archive.db`; atheneum's file must never be opened.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel import connect
from grounded_kernel.evolution.dream import MemoryDreamer


class TestArchiveDbOwnership(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)
        # A file that stands in for atheneum's DB: it exists, and any
        # sqlite open of it by GKH archive code is the bug.
        self.fake_atheneum = self.base / "atheneum.db"
        self.fake_atheneum.touch()
        (self.base / "work").mkdir()
        self.kernel = connect(
            cwd=str(self.base / "work"),
            atheneum_db=str(self.fake_atheneum),
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_close_thread_defaults_to_gkh_owned_archive(self):
        self.kernel.open_thread("t-owned", "ownership test", [])
        resp = self.kernel.close_thread("t-owned", "summary of the thread")
        expected = self.base / "work" / ".gkh" / "archive.db"
        self.assertEqual(resp.payload["archived_to"], str(expected))
        self.assertTrue(expected.exists())
        # Atheneum's DB must not have been touched: no GKH tables inside.
        conn = sqlite3.connect(str(self.fake_atheneum))
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        finally:
            conn.close()
        self.assertNotIn("threads_archive", tables)
        self.assertNotIn("thread_nodes_archive", tables)

    def test_recall_thread_round_trip_via_gkh_archive(self):
        self.kernel.open_thread("t-rt", "round trip", [])
        self.kernel.close_thread("t-rt", "archived summary")
        resp = self.kernel.recall_thread("t-rt")
        self.assertTrue(resp.payload["available"])
        self.assertEqual(resp.payload["summary"], "archived summary")

    def test_explicit_override_still_honored(self):
        override = self.base / "custom-archive.db"
        self.kernel.open_thread("t-ovr", "override", [])
        resp = self.kernel.close_thread(
            "t-ovr", "custom location", archive_db_path=str(override)
        )
        self.assertEqual(resp.payload["archived_to"], str(override))
        self.assertTrue(override.exists())

    def test_dream_pass_never_opens_atheneum_db(self):
        opened = []
        real_connect = sqlite3.connect

        def recording_connect(target, *args, **kwargs):
            opened.append(str(target))
            return real_connect(target, *args, **kwargs)

        kernel = MagicMock()
        kernel._cwd = str(self.base)
        kernel._atheneum_db = self.fake_atheneum
        gkh_archive = self.base / ".gkh" / "archive.db"
        gkh_archive.parent.mkdir(parents=True)
        gkh_archive.touch()  # exists so the dream pass actually opens it
        with patch(
            "grounded_kernel.evolution.dream.sqlite3.connect",
            side_effect=recording_connect,
        ):
            MemoryDreamer.run_dream_pass(kernel, dry_run=True)
        for path in opened:
            self.assertNotEqual(path, str(self.fake_atheneum))
        self.assertIn(str(gkh_archive), opened)


if __name__ == "__main__":
    unittest.main()
