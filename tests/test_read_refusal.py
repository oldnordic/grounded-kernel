"""Tests for read-refusal refinements (run-4 stranded-model evidence):
spec exemption, excerpt in refusal payload, compaction-epoch counter reset."""
import os
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.kernel import Kernel


def _kernel(cwd: str) -> Kernel:
    return Kernel(project="gkh-rust", cwd=cwd, atheneum_db="/nonexistent/atheneum.db", timeout=30, gate_timeout=60)


class TestReadRefusalRefinements(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        Path(self.tmp, "probe.txt").write_text("line\n" * 100, encoding="utf-8")
        spec_dir = Path(self.tmp, "conductor", "tracks", "t")
        spec_dir.mkdir(parents=True)
        Path(spec_dir, "spec.md").write_text("# Spec\n", encoding="utf-8")

    def test_third_read_refuses_with_excerpt(self):
        k = _kernel(self.tmp)
        for _ in range(2):
            k.read("probe.txt")
        r = k.read("probe.txt")
        self.assertFalse(r.payload["available"])
        self.assertTrue(r.payload["refusal"])
        self.assertIn("excerpt_head", r.payload)
        self.assertTrue(r.payload["excerpt_head"].startswith("line"))

    def test_spec_files_never_refuse(self):
        k = _kernel(self.tmp)
        for _ in range(6):
            r = k.read("conductor/tracks/t/spec.md")
            self.assertTrue(r.payload.get("available", True), f"spec read refused on call: {r.payload}")

    def test_compaction_epoch_resets_counts(self):
        k = _kernel(self.tmp)
        for _ in range(2):
            k.read("probe.txt")
        self.assertEqual(k._read_counts.get("probe.txt:0-1000"), 2)
        # Simulate the driver-side compaction epoch reset
        k._read_counts.clear()
        r = k.read("probe.txt")
        self.assertTrue(r.payload.get("available", True))


if __name__ == "__main__":
    unittest.main()
