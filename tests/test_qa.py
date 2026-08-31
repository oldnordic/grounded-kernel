"""Tests for GKH Software Factory QA Phase (P4).

Covers:
- Fresh gate execution
- Banned pattern detection (TODO, FIXME, HACK, etc.)
- Symbol existence audit
- SHA-256 deliverable hashing
- Mandatory Teeth Proof: QA MUST fail a planted doctored deliverable!
"""

import subprocess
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

    def _write_results_tsv(self):
        """The mutation evidence a real mutator phase leaves behind."""
        (self.root / "results.tsv").write_text(
            "commit\tscore\tstatus\tcomplexity_delta\tdescription\n"
            "unknown\t0.500000\tkeep\t+0\tgeneration 1\n",
            encoding="utf-8",
        )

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

        self._write_results_tsv()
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

        self._write_results_tsv()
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

        self._write_results_tsv()
        result = run_qa_phase(manifest, cited_symbols=None)
        self.assertEqual(result.verdict, QAVerdict.PASS)
        self.assertTrue(result.gate_passed)
        self.assertTrue(result.banned_patterns_clean)
        self.assertTrue(result.symbols_verified)
        self.assertEqual(len(result.missing_symbols), 0)

    def test_qa_records_gate_command_receipt(self):
        """The independent gate re-run must leave a CommandReceipt in
        QAResult.command_receipts recording the exact argv that ran
        (['sh', '-c', verify_cmd]) — provenance is structural, not prose."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        manifest = HandoffManifest(
            task_id="receipt_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest)
        gate_receipts = [
            r for r in result.command_receipts
            if r["argv"] == ["sh", "-c", str(test_script)]
        ]
        self.assertEqual(len(gate_receipts), 1)
        self.assertEqual(gate_receipts[0]["returncode"], 0)
        self.assertEqual(gate_receipts[0]["cwd"], str(self.root))
        self.assertFalse(gate_receipts[0]["timed_out"])

    def _init_git_repo(self):
        subprocess.run(["git", "init", "-q"], cwd=str(self.root), check=True)
        subprocess.run(["git", "config", "user.email", "test@test"], cwd=str(self.root), check=True)
        subprocess.run(["git", "config", "user.name", "test"], cwd=str(self.root), check=True)

    def test_qa_fails_when_kept_work_is_uncommitted(self):
        """Real bug found 2026-08-28 (phase2d_verb_registry): a track was marked
        DONE/PASS while the mutator's own changes sat entirely uncommitted -
        one campaign reset away from vanishing. QA must refuse to pass a dirty tree."""
        self._init_git_repo()
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        target = self.root / "module.rs"
        target.write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")
        # Deliberately left uncommitted - this is the exact real bug shape.

        manifest = HandoffManifest(
            task_id="uncommitted_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(target)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=["calculate"])
        self.assertEqual(result.verdict, QAVerdict.FAIL)
        self.assertFalse(result.committed_clean)
        self.assertTrue(any("module.rs" in p for p in result.uncommitted_paths))
        # The rest of the audits still individually pass - only the new
        # commit-state check is what flips the overall verdict.
        self.assertTrue(result.gate_passed)
        self.assertTrue(result.symbols_verified)

    def test_qa_passes_when_kept_work_is_committed(self):
        self._init_git_repo()
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        target = self.root / "module.rs"
        target.write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(self.root), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "kept"], cwd=str(self.root), check=True)

        manifest = HandoffManifest(
            task_id="committed_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(target)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=["calculate"])
        self.assertEqual(result.verdict, QAVerdict.PASS)
        self.assertTrue(result.committed_clean)
        self.assertEqual(len(result.uncommitted_paths), 0)

    def test_symbol_audit_rejects_orphaned_rust_file_not_wired_into_crate(self):
        """Real bug found 2026-08-28 (phase2d_verb_registry): src/verbs.rs
        existed on disk, contained the literal string "VERBS", but was never
        declared via `mod verbs;` anywhere - never compiled, never tested.
        The old text-only search called it VERIFIED. It must not."""
        (self.root / "Cargo.toml").write_text("[package]\nname = \"x\"\n", encoding="utf-8")
        src = self.root / "src"
        src.mkdir()
        (src / "lib.rs").write_text("pub mod exec;\n", encoding="utf-8")
        (src / "exec.rs").write_text("pub fn run() {}\n", encoding="utf-8")
        # Orphan: real file, real text match, but no `mod verbs;` anywhere.
        (src / "verbs.rs").write_text("pub const VERBS: &str = \"registry\";\n", encoding="utf-8")

        ok, missing = audit_cited_symbols(self.root, symbols=["VERBS"])
        self.assertFalse(ok)
        self.assertTrue(any("VERBS" in m for m in missing))

    def test_symbol_audit_accepts_rust_file_actually_wired_into_crate(self):
        (self.root / "Cargo.toml").write_text("[package]\nname = \"x\"\n", encoding="utf-8")
        src = self.root / "src"
        src.mkdir()
        (src / "lib.rs").write_text("pub mod verbs;\n", encoding="utf-8")
        (src / "verbs.rs").write_text("pub const VERBS: &str = \"registry\";\n", encoding="utf-8")

        ok, missing = audit_cited_symbols(self.root, symbols=["VERBS"])
        self.assertTrue(ok)
        self.assertEqual(len(missing), 0)


class TestWiringAuditGate(unittest.TestCase):
    """QA-side rule (C10): a track that declares a new src/**/*.rs target
    MUST have it reachable from a production entry point (mod-declaration
    BFS, same logic as k.audit_wiring), or QA refuses DONE — the
    'Disconnected Island' trap: code that exists and is even cited, but is
    never wired into anything that actually ships."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        (self.root / "Cargo.toml").write_text("[package]\nname = \"x\"\n", encoding="utf-8")
        (self.root / "src").mkdir()
        (self.root / "src" / "lib.rs").write_text("// baseline crate root\n", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_qa_refuses_done_when_new_module_is_orphaned(self):
        """FAIL-FIRST: new src/orphan.rs exists, is untracked, and is never
        `mod`-declared anywhere. QA must refuse the DONE verdict for it."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        orphan = self.root / "src" / "orphan.rs"
        orphan.write_text("pub fn never_called() -> i32 { 1 }\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="orphan_wiring_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(orphan)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        result = run_qa_phase(manifest, cited_symbols=["never_called"])
        self.assertEqual(result.verdict, QAVerdict.FAIL)
        self.assertFalse(result.wiring_ok)
        self.assertIn("src/orphan.rs", result.wiring_orphans)
        self.assertIn("Wiring Audit", Path(manifest.receipt_path).read_text(encoding="utf-8"))

    def test_qa_passes_when_new_module_is_wired(self):
        """Same new file, but properly `mod`-declared into the crate: the
        wiring gate must not be the thing blocking a clean track."""
        test_script = self.root / "verify.sh"
        test_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        test_script.chmod(0o755)

        (self.root / "src" / "lib.rs").write_text("pub mod feature;\n", encoding="utf-8")
        feature = self.root / "src" / "feature.rs"
        feature.write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")

        manifest = HandoffManifest(
            task_id="wired_task",
            spec_path="spec.md",
            verify_cmd=str(test_script),
            targets=[str(feature)],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
        )

        self._write_results_tsv_at(self.root)
        result = run_qa_phase(manifest, cited_symbols=["calculate"])
        self.assertTrue(result.wiring_ok)
        self.assertEqual(result.wiring_orphans, [])
        self.assertEqual(result.verdict, QAVerdict.PASS)

    @staticmethod
    def _write_results_tsv_at(root: Path):
        (root / "results.tsv").write_text(
            "commit\tscore\tstatus\tcomplexity_delta\tdescription\n"
            "unknown\t0.500000\tkeep\t+0\tgeneration 1\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
