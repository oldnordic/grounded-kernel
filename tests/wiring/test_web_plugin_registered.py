"""Wiring test: Proves Kernel plugin manager registers 'web' and routes verbs cleanly."""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.kernel import Kernel
from grounded_kernel.plugins.web import manifest, VERBS


class TestWebPluginRegistered(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_path = self.root / "kernel.db"
        self.db_path.touch()
        self.ath_db = self.root / "atheneum.db"
        self.ath_db.touch()

        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.root),
            atheneum_db=self.ath_db,
            timeout=5,
            gate_timeout=5,
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_web_plugin_manifest_and_verbs_resolution(self):
        # 1. Plugin registry listing contains "web"
        listing = self.k.plugins.listing()
        self.assertIn("web", listing)
        self.assertIn("search HTML endpoint", listing["web"])

        # 2. Web handle resolves manifest and verbs
        web_handle = self.k.plugins.web
        self.assertFalse(web_handle.quarantined)
        self.assertEqual(web_handle.manifest["name"], "web")
        self.assertIn("search", web_handle.verbs)
        self.assertIn("fetch", web_handle.verbs)

        # 3. Invocation of search on empty query returns Response without crashing
        res = self.k.plugin("web").search("", budget=200)
        self.assertFalse(res.payload.get("available"))
        self.assertIn("empty search query", res.payload.get("reason"))


if __name__ == "__main__":
    unittest.main()
