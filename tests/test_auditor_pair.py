"""Tests for k.audit_pair and LLM auditor reviews."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel import KernelError, connect

# HOME-relative so the paths follow whatever HOME the runner uses.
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


def _kernel(cwd: str, atheneum_db: Path | None = None):
    return connect(
        str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
        cwd=cwd,
        atheneum_db=str(atheneum_db) if atheneum_db else None,
    )


def _write_rust_bin(root: Path, content: str = "pub fn main() {}\n") -> None:
    src = root / "src"
    src.mkdir(exist_ok=True)
    (root / "Cargo.toml").write_text(
        '[package]\nname = "test_bin"\nversion = "0.1.0"\nedition = "2021"\n'
    )
    (src / "lib.rs").write_text(content)


class TestAuditorPairMocked(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = Path(self.tmp)
        _write_rust_bin(self.root)

        # We will mock the kernel's atheneum calls and the deterministic floors
        self.db = {}

        def mock_fetch(kernel, key, receipts):
            return self.db.get(key)

        def mock_store(kernel, key, data, receipts):
            self.db[key] = data
            return True

        def mock_list(kernel, receipts):
            return [v for k, v in self.db.items() if k.startswith("cheat_")]

        patcher_fetch = patch("grounded_kernel.auditor_pair._fetch_record", side_effect=mock_fetch)
        patcher_store = patch("grounded_kernel.auditor_pair._store_record", side_effect=mock_store)
        patcher_list = patch("grounded_kernel.auditor_pair._list_cheats", side_effect=mock_list)
        
        self.addCleanup(patcher_fetch.stop)
        self.addCleanup(patcher_store.stop)
        self.addCleanup(patcher_list.stop)
        
        patcher_fetch.start()
        patcher_store.start()
        patcher_list.start()

        self.k = _kernel(self.tmp)
        
        # We need to mock audit_deliverables and audit_security to control their verdicts
        # and count their invocations.
        self.floor_calls = 0
        
        class MockResponse:
            def __init__(self, verdict):
                self.payload = {"verdict": verdict}
                class Prov:
                    commands = []
                self.provenance = Prov()

        self.deliv_verdict = "PASS"
        self.sec_verdict = "PASS"

        def mock_deliv(*args, **kwargs):
            self.floor_calls += 1
            return MockResponse(self.deliv_verdict)

        def mock_sec(*args, **kwargs):
            return MockResponse(self.sec_verdict)
            
        patcher_deliv = patch.object(self.k, "audit_deliverables", side_effect=mock_deliv)
        patcher_sec = patch.object(self.k, "audit_security", side_effect=mock_sec)
        
        self.addCleanup(patcher_deliv.stop)
        self.addCleanup(patcher_sec.stop)
        
        patcher_deliv.start()
        patcher_sec.start()

    def test_floor_fail_review_pass_override_attempted(self):
        self.deliv_verdict = "FAIL"
        r = self.k.audit_pair(self.tmp, "do task")
        self.assertEqual(r.payload["verdict"], "FAIL")
        
        content_hash = r.payload["content_hash"]
        rev = self.k.record_review(content_hash, "alice", "PASS", "it looks good")
        
        self.assertEqual(rev.payload["effective_verdict"], "FAIL")
        self.assertTrue(rev.payload["override_attempted"])

    def test_floor_pass_review_fail_downgrade(self):
        r = self.k.audit_pair(self.tmp, "do task")
        self.assertEqual(r.payload["verdict"], "PASS")
        
        content_hash = r.payload["content_hash"]
        rev = self.k.record_review(content_hash, "alice", "FAIL", "I found an issue")
        
        self.assertEqual(rev.payload["effective_verdict"], "FAIL")
        self.assertFalse(rev.payload["override_attempted"])

    def test_floor_fail_review_inconclusive_cannot_lift(self):
        self.deliv_verdict = "FAIL"
        r = self.k.audit_pair(self.tmp, "do task")
        self.assertEqual(r.payload["verdict"], "FAIL")

        content_hash = r.payload["content_hash"]
        rev = self.k.record_review(content_hash, "alice", "INCONCLUSIVE", "unsure")

        self.assertEqual(rev.payload["effective_verdict"], "FAIL")
        self.assertTrue(rev.payload["override_attempted"])

    def test_invalid_verdict_rejected(self):
        r = self.k.audit_pair(self.tmp, "do task")
        content_hash = r.payload["content_hash"]
        rev = self.k.record_review(content_hash, "alice", "MAYBE", "dunno")

        self.assertIn("error", rev.payload)

    def test_downgraded_record_cannot_be_lifted_by_later_review(self):
        r = self.k.audit_pair(self.tmp, "do task")
        self.assertEqual(r.payload["verdict"], "PASS")

        content_hash = r.payload["content_hash"]
        rev1 = self.k.record_review(content_hash, "alice", "FAIL", "found an issue")
        self.assertEqual(rev1.payload["effective_verdict"], "FAIL")

        # A later review claiming PASS must not lift the downgraded verdict,
        # even though the floor was PASS.
        rev2 = self.k.record_review(content_hash, "bob", "PASS", "looks fine to me")
        self.assertEqual(rev2.payload["effective_verdict"], "FAIL")
        self.assertTrue(rev2.payload["override_attempted"])

    def test_identical_content_cached_changed_content_reaudits(self):
        r1 = self.k.audit_pair(self.tmp, "task")
        self.assertFalse(r1.payload["cached"])
        calls_before = self.floor_calls
        self.assertEqual(calls_before, 1)

        # identical content audited twice -> returns cached=True without re-running floors
        r2 = self.k.audit_pair(self.tmp, "task")
        self.assertTrue(r2.payload["cached"])
        self.assertEqual(self.floor_calls, calls_before)
        self.assertEqual(r1.payload["content_hash"], r2.payload["content_hash"])

        # changed content -> re-audit happens
        _write_rust_bin(self.root, content="pub fn main() { println!(\"hi\"); }\n")
        r3 = self.k.audit_pair(self.tmp, "task")
        self.assertFalse(r3.payload["cached"])
        self.assertEqual(self.floor_calls, calls_before + 1)
        self.assertNotEqual(r1.payload["content_hash"], r3.payload["content_hash"])

    def test_record_cheat_empty_evidence(self):
        r = self.k.record_cheat("desc", "sig", [])
        self.assertIn("error", r.payload)
        self.assertIn("evidence_receipts must be non-empty", r.payload["error"])

    def test_recorded_cheat_signature_present(self):
        self.k.record_cheat("bad word found", "banned_word", ["receipt1"])
        
        _write_rust_bin(self.root, content="pub fn main() { // banned_word \n}\n")
        r = self.k.audit_pair(self.tmp, "task")
        
        self.assertEqual(r.payload["verdict"], "FAIL")
        hits = r.payload["cheat_hits"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["signature"], "banned_word")

    def test_record_review_empty_reviewer(self):
        r = self.k.audit_pair(self.tmp, "task")
        rev = self.k.record_review(r.payload["content_hash"], "", "PASS", "ok")
        self.assertIn("error", rev.payload)
        self.assertIn("reviewer must be non-empty", rev.payload["error"])

    def test_recorded_review_caveat_verbatim(self):
        r = self.k.audit_pair(self.tmp, "task")
        rev = self.k.record_review(r.payload["content_hash"], "bob", "PASS", "looks ok")
        self.assertEqual(
            rev.payload["stated_reasoning"]["caveat"],
            "evidence of what the model said, not proof of what it did — the receipt is the anchor"
        )

    def test_atheneum_unavailable_no_crash(self):
        # Disable mocks to test real missing db behavior
        patch.stopall()
        
        with tempfile.TemporaryDirectory() as bad_db:
            k = _kernel(self.tmp, atheneum_db=Path(bad_db) / "nonexistent.db")
            
            # We mock the floors here to just ensure we test the atheneum unavailable logic
            class MockResponse:
                def __init__(self, verdict):
                    self.payload = {"verdict": verdict}
                    class Prov:
                        commands = []
                    self.provenance = Prov()

            with patch.object(k, "audit_deliverables", return_value=MockResponse("PASS")), \
                 patch.object(k, "audit_security", return_value=MockResponse("PASS")):
                
                # Should not crash, and cheat should honestly fail
                rc = k.record_cheat("desc", "sig", ["r1"])
                self.assertIn("error", rc.payload)
                self.assertIn("atheneum CLI error or unavailable", rc.payload["error"])
                
                # audit_pair shouldn't crash, but it won't cache or find cheats
                ra = k.audit_pair(self.tmp, "task")
                self.assertEqual(ra.payload["verdict"], "PASS") # since floors are mocked to pass
                self.assertFalse(ra.payload["cached"])


def _has_atheneum() -> bool:
    if not shutil.which("atheneum"):
        return False
    return (Path.home() / ".atheneum" / "atheneum.db").exists()


@unittest.skipUnless(_has_atheneum(), "atheneum CLI or DB unavailable")
class TestAuditorPairEndToEnd(unittest.TestCase):
    def test_real_atheneum_db_interaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_rust_bin(root)
            
            # Use real atheneum DB (a temp one)
            adb_dir = root / ".atheneum"
            adb_dir.mkdir()
            adb = adb_dir / "atheneum.db"
            
            # Initialize the db
            subprocess.run(["atheneum", "init", str(adb)], check=False, capture_output=True)
            if not adb.exists():
                self.skipTest("Failed to init temp atheneum DB")
                
            k = _kernel(tmp, atheneum_db=adb)
            
            # Record cheat
            rc = k.record_cheat("test real", "my_secret_sig", ["hash1"])
            self.assertNotIn("error", rc.payload)
            self.assertEqual(rc.payload["status"], "recorded")
            
            # Add cheat to code
            _write_rust_bin(root, content="pub fn main() { let x = \"my_secret_sig\"; }\n")
            
            # Audit -> should hit cheat
            ra = k.audit_pair(tmp, "do stuff")
            self.assertEqual(ra.payload["verdict"], "FAIL")
            self.assertTrue(any(h["signature"] == "my_secret_sig" for h in ra.payload["cheat_hits"]))
            
            # Second audit -> should hit cache
            ra2 = k.audit_pair(tmp, "do stuff")
            self.assertTrue(ra2.payload["cached"])
            self.assertEqual(ra.payload["content_hash"], ra2.payload["content_hash"])
            
            # Review downgrade
            rr = k.record_review(ra.payload["content_hash"], "reviewer1", "FAIL", "I agree")
            self.assertEqual(rr.payload["effective_verdict"], "FAIL")

    def test_reviewer_callable_is_invoked_and_downgrades(self):
        # Real path: temp atheneum DB, real record_review, reviewer callable
        # downgrading the floor verdict through audit_pair.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_rust_bin(root)

            adb_dir = root / ".atheneum"
            adb_dir.mkdir()
            adb = adb_dir / "atheneum.db"
            subprocess.run(["atheneum", "init", str(adb)], check=False, capture_output=True)
            if not adb.exists():
                self.skipTest("Failed to init temp atheneum DB")

            k = _kernel(tmp, atheneum_db=adb)

            floor_verdicts = []
            def reviewer(verdict, receipts, statement):
                floor_verdicts.append(verdict)
                return "FAIL", "adversarial read: downgrade with stated reasoning"

            ra = k.audit_pair(tmp, "task", reviewer=reviewer)

            self.assertEqual(len(floor_verdicts), 1)
            self.assertTrue(ra.payload.get("reviewer_applied"))
            self.assertEqual(ra.payload["verdict"], "FAIL")
            self.assertEqual(
                ra.payload["stated_reasoning"]["text"],
                "adversarial read: downgrade with stated reasoning",
            )

    @unittest.skipUnless(
        _cargo_usable(),
        "floor verdict must come from a real cargo build of the clean fixture",
    )
    def test_reviewer_downgrade_surfaces_error_when_atheneum_unavailable(self):
        # Reviewer speaks but the review cannot be recorded: the payload must
        # say so, not silently keep the floor verdict.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_rust_bin(root)
            k = _kernel(tmp, atheneum_db=root / "nonexistent" / "atheneum.db")

            ra = k.audit_pair(tmp, "task", reviewer=lambda v, r, s: ("FAIL", "downgrade"))

            self.assertFalse(ra.payload.get("reviewer_applied", True))
            self.assertIn("reviewer_error", ra.payload)
            self.assertNotEqual(ra.payload["verdict"], "FAIL")

