"""Tests for GKH Software Factory QA Phase (P4).

Covers:
- Fresh gate execution
- Banned pattern detection (TODO, FIXME, HACK, etc.)
- Symbol existence audit
- SHA-256 deliverable hashing
- Mandatory Teeth Proof: QA MUST fail a planted doctored deliverable!
"""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.pipeline import HandoffManifest
from grounded_kernel.qa import run_qa_phase, QAVerdict, scan_banned_patterns, audit_cited_symbols


class TestQAPhase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_banned_pattern_scanner(self):
        dirty_file = self.root / "dirty.rs"
        dirty_file.write_text("fn foo() { todo!(); }\n", encoding="utf-8")
        
        clean_file = self.root / "clean.rs"
        clean_file.write_text("fn foo() -> i32 { 42 }\n", encoding="utf-8")

        violations = scan_banned_patterns([dirty_file, clean_file])
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].file_path, str(dirty_file))
        self.assertIn("todo", violations[0].pattern)

    def test_cited_symbol_auditor(self):
        target = self.root / "lib.rs"
        target.write_text("pub struct ValidStruct;\npub fn real_function() {}\n", encoding="utf-8")

        # Real symbols pass
        ok, missing = audit_cited_symbols(self.root, ["ValidStruct", "real_function"])
        self.assertTrue(ok)
        self.assertEqual(len(missing), 0)

        # Fabricated symbols fail
        ok, missing = audit_cited_symbols(self.root, ["ValidStruct", "FabricatedGhostSymbol"])
        self.assertFalse(ok)
        self.assertIn("FabricatedGhostSymbol", missing)

    def test_qa_teeth_proof_fails_doctored_deliverable(self):
        """MANDATORY TEETH PROOF: QA MUST fail a deliverable containing banned patterns or ghost citations even if tests pass!"""
        # Create passing script
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        # Create target file with hidden banned TODO
        target = self.root / "module.rs"
        target.write_text("// TODO: clean up later\npub fn calculate() -> i32 { 10 }\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="doctored_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(target)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=["calculate", "NonExistentSymbol"])
        self.assertEqual(result.verdict, QAVerdict.FAIL)
        self.assertFalse(result.banned_patterns_clean)
        self.assertFalse(result.symbols_verified)

    def test_qa_passes_clean_deliverable(self):
        """Clean deliverable with passing verify_cmd, zero banned patterns, and verified symbols MUST PASS."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        target = self.root / "module.rs"
        target.write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="clean_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(target)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=["calculate"])
        self.assertEqual(result.verdict, QAVerdict.PASS)
        self.assertTrue(result.gate_passed)
        self.assertTrue(result.banned_patterns_clean)
        self.assertTrue(result.symbols_verified)
        self.assertTrue((self.root / "qa_receipt.md").exists())

    def test_qa_fails_declared_targets_when_symbols_empty_and_not_in_code(self):
        """Track with declared targets but zero cited symbols and missing code MUST FAIL."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        # Codebase only has a dummy comment/file, does NOT contain required target symbols
        dummy = self.root / "lib.rs"
        dummy.write_text("// baseline without deliverable\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="missing_deliverable_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=["RequiredStruct", "required_verb_function"],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        # No cited_symbols passed (or cited_symbols=[]): QA must NOT auto-pass
        result = run_qa_phase(manifest, cited_symbols=None)
        self.assertEqual(result.verdict, QAVerdict.FAIL)
        self.assertFalse(result.symbols_verified)
        self.assertIn("RequiredStruct", result.missing_symbols)
        self.assertIn("required_verb_function", result.missing_symbols)

    def test_qa_passes_genuine_zero_target_track(self):
        """Genuine zero-target track (no targets declared, no cited symbols) passes fine."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        manifest = HandoffManifest(
            task_id="zero_target_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=None)
        self.assertEqual(result.verdict, QAVerdict.PASS)
        self.assertTrue(result.symbols_verified)
        self.assertEqual(len(result.missing_symbols), 0)

    def test_qa_passes_declared_targets_when_symbols_empty_and_targets_exist(self):
        """Track with declared targets and zero cited symbols passes when targets exist in code."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        target = self.root / "module.rs"
        target.write_text("pub struct ValidStruct;\npub fn calculate() -> i32 { 10 }\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="clean_target_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=["ValidStruct", "calculate"],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=None)
        self.assertEqual(result.verdict, QAVerdict.PASS)
        self.assertTrue(result.gate_passed)
        self.assertTrue(result.banned_patterns_clean)
        self.assertTrue(result.symbols_verified)
        self.assertEqual(len(result.missing_symbols), 0)


if __name__ == "__main__":
    unittest.main()
