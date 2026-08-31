"""Fixture tests for scripts/verify-wiring.sh (C10): a tiny fake Cargo repo
proves the pre-commit gate rejects an orphan src/**/*.rs module and accepts
one properly wired via `mod` declarations from a production entry point."""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "verify-wiring.sh"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)


class TestVerifyWiringScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        (self.repo / "Cargo.toml").write_text("[package]\nname = \"x\"\n", encoding="utf-8")
        src = self.repo / "src"
        src.mkdir()
        (src / "lib.rs").write_text("// baseline crate root\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def _run_gate(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(SCRIPT), str(self.repo)], capture_output=True, text=True
        )

    def test_rejects_orphan_module_never_mod_declared(self):
        """FAIL-FIRST: new src/orphan.rs is staged but never `mod`-declared
        anywhere reachable from src/lib.rs. Gate must fail, listing it."""
        (self.repo / "src" / "orphan.rs").write_text("pub fn never_called() {}\n", encoding="utf-8")
        _git(self.repo, "add", "src/orphan.rs")

        result = self._run_gate()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("src/orphan.rs", result.stderr)
        self.assertIn("orphan module", result.stderr.lower())

    def test_accepts_module_wired_via_mod_declaration(self):
        """Same new file, but `mod feature;` added to the reachable lib.rs:
        the gate must pass cleanly."""
        (self.repo / "src" / "lib.rs").write_text("pub mod feature;\n", encoding="utf-8")
        (self.repo / "src" / "feature.rs").write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")
        _git(self.repo, "add", "src/lib.rs", "src/feature.rs")

        result = self._run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK", result.stdout)

    def test_accepts_module_wired_via_bin_crate_entry_point(self):
        """A src/bin/*.rs file is its own crate root: its `mod` declarations
        resolve to siblings in src/bin/, not a src/bin/<name>/ subdir."""
        bin_dir = self.repo / "src" / "bin"
        bin_dir.mkdir()
        (bin_dir / "tool.rs").write_text("mod helper;\nfn main() {}\n", encoding="utf-8")
        (bin_dir / "helper.rs").write_text("pub fn help() {}\n", encoding="utf-8")
        _git(self.repo, "add", "src/bin/tool.rs", "src/bin/helper.rs")

        result = self._run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_noop_when_no_new_rust_files_staged(self):
        (self.repo / "README.md").write_text("docs\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")

        result = self._run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no new", result.stdout.lower())

    def test_respects_entry_point_override_env_var(self):
        """A custom entry point (e.g. a non-standard crate layout) can be
        configured; a module only reachable from the default roots is then
        correctly reported as an orphan relative to the override."""
        (self.repo / "src" / "lib.rs").write_text("pub mod feature;\n", encoding="utf-8")
        (self.repo / "src" / "feature.rs").write_text("pub fn calculate() -> i32 { 10 }\n", encoding="utf-8")
        alt = self.repo / "src" / "alt_root.rs"
        alt.write_text("// alternate entry point, does not mod-declare feature\n", encoding="utf-8")
        _git(self.repo, "add", "src/lib.rs", "src/feature.rs", "src/alt_root.rs")

        env = {"VERIFY_WIRING_ENTRY_POINTS": "src/alt_root.rs"}
        import os
        result = subprocess.run(
            [str(SCRIPT), str(self.repo)], capture_output=True, text=True,
            env={**os.environ, **env},
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("src/feature.rs", result.stderr)


if __name__ == "__main__":
    unittest.main()
