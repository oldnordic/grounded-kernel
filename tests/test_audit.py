"""Tests for k.audit_deliverables — the deterministic floor of the auditor.

Fixtures are scratch projects built at test time in tempfile dirs (no repo
state touched). The clean-crate fixture is skipped cleanly when cargo is
unavailable. Run from the project root:

    PYTHONPATH=src /home/feanor/Projects/.venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel import KernelError, connect

# HOME-relative so the path follows whatever HOME the runner uses.
MAGELLAN_DB = Path.home() / ".magellan" / "magellan" / "magellan.db"


def _cargo_usable() -> bool:
    """A rustup shim can be on PATH with no default toolchain configured
    (e.g. a scratch HOME) — probe that cargo actually runs, not just exists."""
    cargo = shutil.which("cargo")
    if not cargo:
        return False
    try:
        probe = subprocess.run([cargo, "--version"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _kernel(cwd: str):
    # audit_deliverables never queries the code index, but connect() still
    # needs one to exist — same fallback as test_kernel.TestVerify.
    return connect(
        str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
        cwd=cwd,
    )


def _write_bad_bin(root: Path) -> None:
    """A tiny Rust bin with a deliberate todo!() at src/main.rs:3."""
    (root / "src").mkdir()
    (root / "Cargo.toml").write_text(
        '[package]\nname = "bad"\nversion = "0.1.0"\nedition = "2021"\n'
    )
    (root / "src" / "main.rs").write_text(
        "fn main() {\n"
        '    println!("start");\n'
        '    todo!("implement the rest");\n'
        "}\n"
    )


class TestBannedScanFails(unittest.TestCase):
    def test_todo_macro_fails_naming_file_and_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_bad_bin(Path(tmp))
            r = _kernel(tmp).audit_deliverables(tmp)
        self.assertEqual(r["verdict"], "FAIL")
        scan = r["checks"]["banned_scan"]
        self.assertEqual(scan["status"], "FAIL")
        self.assertEqual(scan["language"], "rust")
        todo_hits = [h for h in scan["hits"] if h["pattern"] == "todo!"]
        self.assertEqual(len(todo_hits), 1)
        self.assertEqual(todo_hits[0]["file"], "src/main.rs")
        self.assertEqual(todo_hits[0]["line"], 3)
        self.assertTrue(
            any("src/main.rs:3" in f for f in r["failures"]),
            f"failures summary must name file:line: {r['failures']}",
        )

    def test_allow_without_reason_fails_allow_with_reason_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "lib.rs").write_text(
                "#[allow(clippy::needless_return)]\n"
                "pub fn a() {}\n"
                '#[allow(dead_code, reason = "used by ffi")]\n'
                "pub fn b() {}\n"
            )
            r = _kernel(tmp).audit_deliverables(tmp)
        self.assertEqual(r["verdict"], "FAIL")
        allow_hits = [
            h for h in r["checks"]["banned_scan"]["hits"] if "allow" in h["pattern"]
        ]
        self.assertEqual(len(allow_hits), 1)
        self.assertEqual(allow_hits[0]["line"], 1)  # the reason-less one only

    def test_stub_returns_flagged_except_agents_md_cfg_test_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "lib.rs").write_text(
                "pub fn fake() -> bool { return true; }\n"
                "#[cfg(test)] fn helper() -> bool { return false; }\n"
            )
            r = _kernel(tmp).audit_deliverables(tmp)
        hits = [
            h
            for h in r["checks"]["banned_scan"]["hits"]
            if h["pattern"] == "hardcoded stub return"
        ]
        # AGENTS.md's grep -v '#\[cfg(test)' is line-level: line 2 is its
        # only sanctioned exclusion; line 1 must still be flagged.
        self.assertEqual([h["line"] for h in hits], [1])


@unittest.skipUnless(_cargo_usable(), "cargo toolchain unusable or unavailable")
class TestCleanRustLibPasses(unittest.TestCase):
    def test_clean_lib_passes_with_cargo_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cleanlib"
            subprocess.run(
                ["cargo", "new", "--lib", "--vcs", "none", str(root)],
                check=True,
                capture_output=True,
            )
            r = _kernel(tmp).audit_deliverables(str(root))
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["checks"]["banned_scan"]["status"], "PASS")
        test_check = r["checks"]["test_reexecution"]
        self.assertEqual(test_check["status"], "PASS")
        self.assertTrue(test_check["result_line"].startswith("test result: ok"))
        # The auditor re-executed cargo test ITSELF; the raw output is the receipt.
        cargo = [c for c in r.provenance.commands if c.argv[:2] == ("cargo", "test")]
        self.assertTrue(cargo, "no cargo receipt in provenance")
        self.assertEqual(cargo[0].returncode, 0)
        self.assertIn("test result: ok", cargo[0].stdout)


class TestClaimVerification(unittest.TestCase):
    def test_wrong_expected_substring_fails_with_both_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _kernel(tmp).audit_deliverables(
                tmp,
                claims=[{"command": "printf 'hello\\n'", "expected_substring": "goodbye"}],
            )
        self.assertEqual(r["verdict"], "FAIL")
        claims_check = r["checks"]["claims"]
        self.assertEqual(claims_check["status"], "FAIL")
        entry = claims_check["results"][0]
        self.assertEqual(entry["expected_substring"], "goodbye")
        self.assertIn("hello", entry["stdout_tail"])  # actual output recorded
        # and the re-executed command is in provenance, re-runnable via k.rerun
        self.assertTrue(any(c.argv[0] == "sh" for c in r.provenance.commands))

    def test_malformed_claim_is_a_caller_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KernelError):
                _kernel(tmp).audit_deliverables(tmp, claims=[{"command": "echo hi"}])


class TestInconclusiveHonesty(unittest.TestCase):
    def test_no_build_system_is_inconclusive_never_a_fake_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "notes.txt").write_text("just notes\n")
            r = _kernel(tmp).audit_deliverables(
                tmp,
                claims=[{"command": "printf 'ok\\n'", "expected_substring": "ok"}],
            )
        # Every check that ran passed, but tests could not be re-executed —
        # so the verdict is INCONCLUSIVE, not PASS.
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        self.assertEqual(r["checks"]["claims"]["status"], "PASS")
        test_check = r["checks"]["test_reexecution"]
        self.assertEqual(test_check["status"], "INCONCLUSIVE")
        self.assertIn("no Cargo.toml", test_check["note"])
        scan = r["checks"]["banned_scan"]
        self.assertEqual(scan["status"], "INCONCLUSIVE")
        self.assertIn("covered nothing", scan["note"])


class TestAuditHonestyStructural(unittest.TestCase):
    def test_missing_path_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KernelError):
                _kernel(tmp).audit_deliverables(str(Path(tmp) / "gone"))

    def test_verdict_tiers_and_provenance_always_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_bad_bin(Path(tmp))
            r = _kernel(tmp).audit_deliverables(tmp)
        self.assertIn(r["verdict"], ("PASS", "FAIL", "INCONCLUSIVE"))
        self.assertEqual(
            set(r["checks"]), {"banned_scan", "test_reexecution"}
        )
        self.assertIsNotNone(r.provenance)  # mandatory by construction
        self.assertTrue(r.provenance.timestamp)


if __name__ == "__main__":
    unittest.main()
