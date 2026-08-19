"""Tests for audit fixes:
- Fix 1: pattern-table literal exemptions in auditor modules
- Fix 2: pyproject.toml / pytest test re-execution
- Fix 3: diff-scoped banned_scan with scan_scope parameter
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel import KernelError, connect
from grounded_kernel.audit import _scan_file

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")
REPO_ROOT = Path(__file__).resolve().parent.parent


def _kernel(cwd: str):
    return connect(
        str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
        cwd=cwd,
    )


class TestPatternTableExemption(unittest.TestCase):
    def test_audit_py_marker_patterns_region_no_hits(self):
        """Test a: audit.py's own MARKER_PATTERNS region does not produce banned_scan hits."""
        audit_file = REPO_ROOT / "src" / "grounded_kernel" / "audit.py"
        self.assertTrue(audit_file.exists(), f"{audit_file} must exist")
        hits = _scan_file(audit_file, REPO_ROOT, "python")
        # Line numbers ~34-45 contain MARKER_PATTERNS definitions
        marker_pattern_hits = [
            h for h in hits
            if 30 <= (h["line"] or 0) <= 50
        ]
        self.assertEqual(
            marker_pattern_hits,
            [],
            f"Expected no hits in MARKER_PATTERNS region of audit.py, got: {marker_pattern_hits}",
        )

    def test_non_auditor_file_with_literal_is_flagged(self):
        """String literals in non-auditor modules are still flagged."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "other.py").write_text('PATTERNS = ("TODO", "fixme")\n')
            hits = _scan_file(root / "src" / "other.py", root, "python")
            self.assertEqual(len(hits), 2)


class TestPyprojectTestReexecution(unittest.TestCase):
    @unittest.skipUnless(shutil.which("uv"), "uv unavailable")
    def test_passing_python_project_passes_and_runs_pytest(self):
        """Test b: Fixture Python project (pyproject.toml + passing pytest test): test_reexecution PASS and ran pytest."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "test-pkg"\nversion = "0.1.0"\n[dependency-groups]\ndev = ["pytest>=8"]\n'
            )
            (root / "tests").mkdir()
            (root / "tests" / "test_ok.py").write_text(
                "def test_passing():\n    assert 1 + 1 == 2\n"
            )
            r = _kernel(tmp).audit_deliverables(str(root))

        self.assertEqual(r["verdict"], "PASS")
        test_check = r["checks"]["test_reexecution"]
        self.assertEqual(test_check["status"], "PASS")
        self.assertEqual(test_check["argv"], ["uv", "run", "pytest", "tests/", "-q"])
        self.assertEqual(test_check["returncode"], 0)
        self.assertIn("passed", test_check["result_line"])
        pytest_cmds = [
            c for c in r.provenance.commands if "pytest" in c.argv or ("uv" in c.argv and "pytest" in c.argv)
        ]
        self.assertTrue(pytest_cmds, "no pytest receipt in provenance")
        self.assertEqual(pytest_cmds[0].returncode, 0)

    @unittest.skipUnless(shutil.which("uv"), "uv unavailable")
    def test_failing_python_project_fails(self):
        """Test c: Fixture Python project with a failing test: returns FAIL."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "test-pkg"\nversion = "0.1.0"\n[dependency-groups]\ndev = ["pytest>=8"]\n'
            )
            (root / "tests").mkdir()
            (root / "tests" / "test_fail.py").write_text(
                "def test_failure():\n    assert 1 == 2\n"
            )
            r = _kernel(tmp).audit_deliverables(str(root))

        self.assertEqual(r["verdict"], "FAIL")
        test_check = r["checks"]["test_reexecution"]
        self.assertEqual(test_check["status"], "FAIL")
        self.assertNotEqual(test_check["returncode"], 0)

    @unittest.skipUnless(shutil.which("uv"), "uv unavailable")
    def test_pytest_spawn_failure_returns_inconclusive(self):
        """If pytest fails to spawn (e.g. not installed in venv), test_reexecution is INCONCLUSIVE."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "test-pkg"\nversion = "0.1.0"\n'
            )
            (root / "tests").mkdir()
            (root / "tests" / "test_ok.py").write_text(
                "def test_passing():\n    assert 1 + 1 == 2\n"
            )
            k = _kernel(tmp)
            orig_run = k._run

            def fake_run(argv, receipts, cwd=None, timeout=None):
                if "pytest" in argv:
                    from grounded_kernel.receipts import CommandReceipt
                    r = CommandReceipt(
                        argv=tuple(argv),
                        cwd=str(cwd or root),
                        returncode=2,
                        stdout="",
                        stderr="error: Failed to spawn: `pytest`\n  Caused by: No such file or directory (os error 2)\n",
                        started_at="2026-08-19T12:00:00Z",
                        duration_ms=10,
                    )
                    receipts.append(r)
                    return r
                return orig_run(argv, receipts, cwd=cwd, timeout=timeout)

            k._run = fake_run
            r = k.audit_deliverables(str(root))

        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        test_check = r["checks"]["test_reexecution"]
        self.assertEqual(test_check["status"], "INCONCLUSIVE")
        self.assertEqual(
            test_check["note"],
            "pytest not installed in project environment — tests were NOT re-executed",
        )




class TestDiffScopedBannedScan(unittest.TestCase):
    def test_repo_zero_changed_files_passes_with_note(self):
        """Test d: Repo with zero changed files: banned_scan PASS with the no-changes note."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True)
            (root / "src").mkdir()
            (root / "src" / "clean.py").write_text("def foo():\n    return 42\n")
            (root / "Cargo.toml").write_text('[package]\nname="clean"\nversion="0.1.0"\n')
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(root), check=True, capture_output=True)

            r = _kernel(tmp).audit_deliverables(str(root))

        scan = r["checks"]["banned_scan"]
        self.assertEqual(scan["status"], "PASS")
        self.assertEqual(scan["files_scanned"], 0)
        self.assertEqual(scan["note"], "no changed files — nothing to scan")

    def test_changed_file_with_stub_fails_banned_scan(self):
        """Test e: Changed file containing a real stub marker: banned_scan FAIL with that hit."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True)
            (root / "src").mkdir()
            (root / "src" / "module.py").write_text("def foo():\n    return 42\n")
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(root), check=True, capture_output=True)

            # Modify file to add a TODO
            (root / "src" / "module.py").write_text("def foo():\n    # TODO: implement real logic\n    return 42\n")

            r = _kernel(tmp).audit_deliverables(str(root))

        self.assertEqual(r["verdict"], "FAIL")
        scan = r["checks"]["banned_scan"]
        self.assertEqual(scan["status"], "FAIL")
        self.assertEqual(scan["files_scanned"], 1)
        self.assertEqual(len(scan["hits"]), 1)
        self.assertEqual(scan["hits"][0]["pattern"], "TODO")

    def test_unchanged_file_with_preexisting_marker_not_flagged_under_diff_scope_flagged_under_repo_scope(self):
        """Test f: Unchanged file containing pre-existing marker: NOT flagged under default scope; IS flagged under scan_scope='repo'."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True)
            (root / "src").mkdir()
            (root / "src" / "debt.py").write_text("# TODO: pre-existing technical debt\ndef old():\n    pass\n")
            (root / "src" / "clean.py").write_text("def clean():\n    return 1\n")
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(root), check=True, capture_output=True)

            # Modify only clean.py (without any markers)
            (root / "src" / "clean.py").write_text("def clean():\n    return 2\n")

            # Default diff-scope scan: debt.py was unchanged, clean.py has no markers -> banned_scan PASS
            r_diff = _kernel(tmp).audit_deliverables(str(root))
            self.assertEqual(r_diff["checks"]["banned_scan"]["status"], "PASS")
            self.assertEqual(r_diff["checks"]["banned_scan"]["files_scanned"], 1)

            # Explicit repo-scope scan: debt.py is scanned -> banned_scan FAIL
            r_repo = _kernel(tmp).audit_deliverables(str(root), scan_scope="repo")
            self.assertEqual(r_repo["checks"]["banned_scan"]["status"], "FAIL")
            todo_hits = [h for h in r_repo["checks"]["banned_scan"]["hits"] if h["pattern"] == "TODO"]
            self.assertEqual(len(todo_hits), 1)
            self.assertEqual(todo_hits[0]["file"], "src/debt.py")


if __name__ == "__main__":
    unittest.main()
