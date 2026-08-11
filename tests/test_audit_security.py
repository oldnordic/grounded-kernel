"""Tests for k.audit_security — the deterministic floor of the security auditor.

Fixtures are scratch trees built at test time in tempfile dirs (no repo
state touched). The fake AWS key below is AWS's own documentation example
key — it exists precisely so tests like this never need a real one. Run
from the project root:

    PYTHONPATH=src /home/feanor/Projects/.venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel import KernelError, connect

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")

# AWS's published documentation example key (AKIA + 16 chars).
FAKE_AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
FAKE_PASSWORD = "hunter2-supersecret-value"


def _kernel(cwd: str):
    # audit_security never queries the code index, but connect() still
    # needs one to exist — same fallback as test_kernel.TestVerify.
    return connect(
        str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
        cwd=cwd,
    )


def _git_init(root: Path) -> None:
    """Commit everything so the dependency-delta check has a clean HEAD."""
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=test@test", "-c", "user.name=test",
         "commit", "-m", "fixture"],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _write_secret_tree(root: Path) -> None:
    (root / "config.py").write_text(
        f'AWS_KEY = "{FAKE_AWS_KEY}"\n'
        f'password = "{FAKE_PASSWORD}"\n'
    )
    (root / "cert.pem").write_text(
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "ZmFrZS1ib2R5LW5vdC1hLXJlYWwta2V5\n"
        "-----END RSA PRIVATE KEY-----\n"
    )


def _write_dangerous_tree(root: Path) -> None:
    (root / "tool.py").write_text(
        "import subprocess\n"
        "\n"
        "def run(cmd):\n"
        "    return subprocess.run(cmd, shell=True)\n"
        "\n"
        "def calc(expr):\n"
        "    return eval(expr)\n"
    )


def _write_clean_tree(root: Path) -> None:
    (root / "hello.py").write_text(
        "def main():\n"
        "    return 1\n"
    )


class TestSecretScanFails(unittest.TestCase):
    def test_secrets_fail_and_values_are_masked_everywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_secret_tree(Path(tmp))
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "FAIL")
        scan = r["checks"]["secret_scan"]
        self.assertEqual(scan["status"], "FAIL")
        patterns = {h["pattern"] for h in scan["hits"]}
        self.assertIn("AWS access key ID", patterns)
        self.assertIn("private key block", patterns)
        self.assertIn("hardcoded credential assignment", patterns)
        # Masking test: no secret VALUE appears anywhere in the response —
        # payload, failures, warnings, or provenance receipts.
        blob = json.dumps(r.to_dict())
        self.assertNotIn(FAKE_AWS_KEY, blob)
        self.assertNotIn("IOSFODNN7EXAMPLE", blob)
        self.assertNotIn(FAKE_PASSWORD, blob)
        self.assertIn("AKIA...", blob)  # masked form: first 4 chars + "..."
        self.assertIn("hunt...", blob)
        # Hits name file:line + pattern, not the line text.
        aws_hit = next(
            h for h in scan["hits"] if h["pattern"] == "AWS access key ID"
        )
        self.assertEqual(aws_hit["file"], "config.py")
        self.assertEqual(aws_hit["line"], 1)
        self.assertNotIn("text", aws_hit)

    def test_dotenv_with_real_values_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text("DATABASE_URL=postgres://real:creds@db/x\nEMPTY=\n")
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "FAIL")
        hits = [
            h
            for h in r["checks"]["secret_scan"]["hits"]
            if h["pattern"] == "dotenv file with a real value"
        ]
        self.assertEqual(len(hits), 1)  # the empty assignment is not a hit
        self.assertEqual(hits[0]["line"], 1)
        self.assertNotIn("postgres://real:creds@db/x", json.dumps(r.to_dict()))

    def test_skip_dirs_and_binaries_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "node_modules").mkdir()
            (root / "node_modules" / "leak.js").write_text(f'k = "{FAKE_AWS_KEY}"\n')
            (root / "blob.bin").write_bytes(b"\x00\x01" + FAKE_AWS_KEY.encode())
            _write_clean_tree(root)
            _git_init(root)
            r = _kernel(tmp).audit_security(tmp)
        scan = r["checks"]["secret_scan"]
        self.assertEqual(scan["status"], "PASS")
        self.assertEqual(scan["skipped_binary"], 1)
        self.assertEqual(r["verdict"], "PASS")


class TestDangerousCallsWarnNotFail(unittest.TestCase):
    def test_eval_and_shell_true_inconclusive_with_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_dangerous_tree(root)
            _git_init(root)  # clean HEAD: the only findings are the calls
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        self.assertEqual(r["checks"]["secret_scan"]["status"], "PASS")
        dangerous = r["checks"]["dangerous_calls"]
        self.assertEqual(dangerous["status"], "PASS")  # scan ran; WARNING-level
        names = {w["pattern"] for w in dangerous["warnings"]}
        self.assertIn("eval()", names)
        self.assertIn("subprocess with shell=True", names)
        # WARNING-level: no check FAILs, yet PASS is blocked.
        statuses = [c["status"] for c in r["checks"].values()]
        self.assertNotIn("FAIL", statuses)
        self.assertTrue(r["warnings"])
        self.assertIn("WARNING-level", r["verdict_reason"])


class TestDependencyDeltasWarnNotFail(unittest.TestCase):
    def test_uncommitted_manifest_delta_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_clean_tree(root)
            (root / "pyproject.toml").write_text('[project]\nname = "x"\n')
            _git_init(root)
            # Uncommitted modification to the tracked manifest.
            (root / "pyproject.toml").write_text(
                '[project]\nname = "x"\ndependencies = ["smuggled"]\n'
            )
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        dep = r["checks"]["dependency_deltas"]
        self.assertEqual(dep["status"], "PASS")  # git ran; delta is WARNING-level
        self.assertTrue(any("pyproject.toml" in ln for ln in dep["uncommitted_manifest_changes"]))
        self.assertTrue(dep["warnings"])

    def test_non_git_tree_marks_delta_check_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_clean_tree(Path(tmp))
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        dep = r["checks"]["dependency_deltas"]
        self.assertEqual(dep["status"], "INCONCLUSIVE")
        self.assertIn("not inside a git work tree", dep["note"])
        self.assertFalse(r["warnings"])  # blocked, not warned


class TestCleanTreePasses(unittest.TestCase):
    def test_clean_committed_tree_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_clean_tree(root)
            _git_init(root)
            r = _kernel(tmp).audit_security(tmp)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(
            {name: c["status"] for name, c in r["checks"].items()},
            {
                "secret_scan": "PASS",
                "dangerous_calls": "PASS",
                "dependency_deltas": "PASS",
            },
        )
        self.assertEqual(r["warnings"], [])
        self.assertEqual(r["failures"], [])


class TestSecurityHonestyStructural(unittest.TestCase):
    def test_missing_path_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KernelError):
                _kernel(tmp).audit_security(str(Path(tmp) / "gone"))

    def test_provenance_commands_present_on_every_response(self):
        builders = (_write_secret_tree, _write_dangerous_tree, _write_clean_tree)
        for build in builders:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                build(root)
                _git_init(root)
                r = _kernel(tmp).audit_security(tmp)
            with self.subTest(fixture=build.__name__):
                self.assertIsNotNone(r.provenance)  # mandatory by construction
                self.assertTrue(r.provenance.timestamp)
                self.assertTrue(
                    r.provenance.commands,
                    "every audit_security response must carry command receipts "
                    "(the git probes run even on clean trees)",
                )
                for c in r.provenance.commands:
                    self.assertEqual(c.argv[0], "git")
                self.assertIn(r["verdict"], ("PASS", "FAIL", "INCONCLUSIVE"))


if __name__ == "__main__":
    unittest.main()
