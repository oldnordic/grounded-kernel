import sys
import tempfile
import unittest
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from scripts.banned_patterns_lint import REPO_ROOT, run_lint, scan_file


class TestBannedPatternsLint(unittest.TestCase):
    def test_repo_has_zero_banned_patterns(self):
        """Structural gate: repository production source must have 0 banned patterns."""
        exit_code = run_lint(REPO_ROOT)
        self.assertEqual(exit_code, 0, "Banned patterns found in production codebase!")

    def test_banned_patterns_scanner_catches_violations(self):
        """Fail-first verification: scanner must catch prohibited comments and stubs."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            bad_py = tmp_root / "src" / "bad.py"
            bad_py.parent.mkdir(parents=True)
            bad_py.write_text("# TODO: fix this temporary hack later\n", encoding="utf-8")

            hits = scan_file(bad_py, tmp_root)
            self.assertGreater(len(hits), 0)
            self.assertIn("TODO", hits[0]["pattern"])

            bad_rs = tmp_root / "src" / "bad.rs"
            bad_rs.write_text("fn foo() { todo!(); }\n#[allow(dead_code)]\nfn bar() {}\n", encoding="utf-8")
            hits_rs = scan_file(bad_rs, tmp_root)
            self.assertEqual(len(hits_rs), 2)


if __name__ == "__main__":
    unittest.main()
