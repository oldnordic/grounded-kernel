"""Tests for GKH Codebase Onboarding & Repository Map Plugin (repomap).

Verifies:
- Authoritative manifest detection vs extension breakdown
- Command detection table (Rust, Python unittest, Python pytest, Node, Go)
- Abstention invariant: Manifest-less directory MUST return 'UNKNOWN' (Zero fabrication)
- Honest unavailability for nonexistent paths
- Git state tracking through kernel receipts
- Conductor track & readiness counts
"""

import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel import connect


class TestRepomapPlugin(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        # Kernel fixture: a valid (header-correct) SQLite DB in the temp dir,
        # connected by explicit path. A project name like "test_project" only
        # resolves on machines that happen to have that leftover unified index.
        # sqlite3 writes the header on the first transaction — a bare
        # connect/close leaves a 0-byte file, which connect() rightly rejects.
        self.db_path = self.root / "gkh-repomap-test.db"
        init_conn = sqlite3.connect(self.db_path)
        init_conn.execute("CREATE TABLE _init (id INTEGER)")
        init_conn.close()
        self.k = connect(str(self.db_path), cwd=str(self.root), timeout=10)
        # git commits need an identity; CI runners and scratch HOMEs have no
        # ~/.gitconfig. Provide one via the environment (inherited by every
        # subprocess this test spawns) instead of touching global git config.
        self._git_env = {
            k: os.environ.get(k)
            for k in (
                "GIT_AUTHOR_NAME",
                "GIT_AUTHOR_EMAIL",
                "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL",
            )
        }
        os.environ["GIT_AUTHOR_NAME"] = "GKH Test"
        os.environ["GIT_AUTHOR_EMAIL"] = "gkh-test@example.invalid"
        os.environ["GIT_COMMITTER_NAME"] = "GKH Test"
        os.environ["GIT_COMMITTER_EMAIL"] = "gkh-test@example.invalid"

    def tearDown(self):
        for k, v in self._git_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp_dir.cleanup()

    def test_pure_rust_fixture(self):
        rust_repo = self.root / "rust_app"
        rust_repo.mkdir()
        (rust_repo / "Cargo.toml").write_text("[package]\nname = 'rust_app'\nversion = '0.1.0'\n", encoding="utf-8")
        src_dir = rust_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn add(a: i32, b: i32) -> i32 { a + b }\n", encoding="utf-8")

        res = self.k.map_repo(str(rust_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertIn("cargo", res.payload.get("manifests", {}))
        self.assertEqual(res.payload.get("build_cmd"), "cargo build")
        self.assertEqual(res.payload.get("test_cmd"), "cargo test --lib")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "cargo test --lib")
        self.assertIn("src/lib.rs", res.payload.get("entry_points", []))

    def test_cargo_features_and_kernel_presence(self):
        """When Cargo.toml has a GPU feature (e.g. hip) AND kernel files exist, append --features <name> and -- --test-threads=1."""
        gpu_repo = self.root / "gpu_app"
        gpu_repo.mkdir()
        (gpu_repo / "Cargo.toml").write_text(
            "[package]\nname = 'gpu_app'\nversion = '0.1.0'\n\n[features]\ndefault = []\nhip = []\n",
            encoding="utf-8",
        )
        src_dir = gpu_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn run() {}\n", encoding="utf-8")
        kernel_dir = src_dir / "hip_kernels"
        kernel_dir.mkdir()
        (kernel_dir / "flash_attn.cu").write_text("// kernel\n", encoding="utf-8")

        res = self.k.map_repo(str(gpu_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertEqual(res.payload.get("test_cmd"), "cargo test --lib --features hip -- --test-threads=1")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "cargo test --lib --features hip -- --test-threads=1")
        self.assertEqual(res.payload.get("kernel_patterns_suggested"), "*.cu,hip_kernels/*")

    def test_cargo_kernel_presence_without_gpu_feature(self):
        """When kernel files exist but no GPU feature in Cargo.toml, append -- --test-threads=1 without --features."""
        kernel_repo = self.root / "kernel_no_feat_app"
        kernel_repo.mkdir()
        (kernel_repo / "Cargo.toml").write_text(
            "[package]\nname = 'kernel_no_feat'\nversion = '0.1.0'\n\n[features]\ndefault = []\nother = []\n",
            encoding="utf-8",
        )
        src_dir = kernel_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn run() {}\n", encoding="utf-8")
        (src_dir / "matmul.hip").write_text("// hip kernel\n", encoding="utf-8")

        res = self.k.map_repo(str(kernel_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertEqual(res.payload.get("test_cmd"), "cargo test --lib -- --test-threads=1")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "cargo test --lib -- --test-threads=1")
        self.assertEqual(res.payload.get("kernel_patterns_suggested"), "*.hip")

    def test_cargo_gpu_feature_without_kernel_files(self):
        """When Cargo.toml declares a GPU feature but no kernel files exist, do not append feature or threads."""
        no_kernel_repo = self.root / "no_kernel_app"
        no_kernel_repo.mkdir()
        (no_kernel_repo / "Cargo.toml").write_text(
            "[package]\nname = 'no_kernel'\nversion = '0.1.0'\n\n[features]\ndefault = []\nhip = []\n",
            encoding="utf-8",
        )
        src_dir = no_kernel_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn run() {}\n", encoding="utf-8")

        res = self.k.map_repo(str(no_kernel_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertEqual(res.payload.get("test_cmd"), "cargo test --lib")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "cargo test --lib")
        self.assertIsNone(res.payload.get("kernel_patterns_suggested"))

    def test_python_unittest_fixture(self):
        py_repo = self.root / "py_unittest_app"
        py_repo.mkdir()
        (py_repo / "pyproject.toml").write_text("[project]\nname = 'py_app'\nversion = '0.1.0'\n", encoding="utf-8")
        src_dir = py_repo / "src"
        src_dir.mkdir()
        (src_dir / "app.py").write_text("def run(): pass\n", encoding="utf-8")
        tests_dir = py_repo / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_app.py").write_text("import unittest\nclass T(unittest.TestCase): pass\n", encoding="utf-8")

        res = self.k.map_repo(str(py_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertIn("python", res.payload.get("manifests", {}))
        self.assertEqual(res.payload.get("test_cmd"), "python -m unittest discover -s tests")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "python -m unittest discover -s tests")

    def test_python_pytest_fixture(self):
        py_repo = self.root / "py_pytest_app"
        py_repo.mkdir()
        (py_repo / "pyproject.toml").write_text("[project]\nname = 'py_app'\nversion = '0.1.0'\n", encoding="utf-8")
        (py_repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        tests_dir = py_repo / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_app.py").write_text("import pytest\ndef test_feature(): assert True\n", encoding="utf-8")

        res = self.k.map_repo(str(py_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertIn("python", res.payload.get("manifests", {}))
        self.assertEqual(res.payload.get("test_cmd"), "python -m pytest tests/ -q")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "python -m pytest tests/ -q")

    def test_mixed_rust_python_fixture(self):
        mixed_repo = self.root / "mixed_app"
        mixed_repo.mkdir()
        (mixed_repo / "Cargo.toml").write_text("[package]\nname = 'mixed'\n", encoding="utf-8")
        (mixed_repo / "pyproject.toml").write_text("[project]\nname = 'mixed'\n", encoding="utf-8")
        src_dir = mixed_repo / "src"
        src_dir.mkdir()
        (src_dir / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
        (mixed_repo / "helper.py").write_text("print(1)\n", encoding="utf-8")

        res = self.k.map_repo(str(mixed_repo))
        self.assertTrue(res.payload.get("exists"))
        manifests = res.payload.get("manifests", {})
        self.assertIn("cargo", manifests)
        self.assertIn("python", manifests)
        langs = {l["lang"] for l in res.payload.get("languages", [])}
        self.assertIn("Rust", langs)
        self.assertIn("Python", langs)

    def test_manifest_less_dir_abstains_with_unknown(self):
        """ZERO FABRICATION RULE: Directory without manifests must return 'UNKNOWN' for commands."""
        empty_repo = self.root / "plain_dir"
        empty_repo.mkdir()
        (empty_repo / "notes.txt").write_text("some notes\n", encoding="utf-8")
        (empty_repo / "script.sh").write_text("echo hello\n", encoding="utf-8")

        res = self.k.map_repo(str(empty_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertEqual(res.payload.get("manifests"), {})
        self.assertEqual(res.payload.get("build_cmd"), "UNKNOWN")
        self.assertEqual(res.payload.get("test_cmd"), "UNKNOWN")
        self.assertEqual(res.payload.get("verify_cmd_suggested"), "UNKNOWN")

    def test_nonexistent_path_honest_unavailability(self):
        """Honest unavailability payload when path does not exist."""
        fake_path = self.root / "does_not_exist"
        res = self.k.map_repo(str(fake_path))
        self.assertFalse(res.payload.get("exists"))
        self.assertFalse(res.payload.get("available"))
        self.assertIn("does not exist", res.payload.get("reason", ""))

    def test_git_and_conductor_detection(self):
        """Verifies git metadata and conductor track counts."""
        git_repo = self.root / "git_conductor_app"
        git_repo.mkdir()
        subprocess.run(["git", "init"], cwd=str(git_repo), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        (git_repo / "Cargo.toml").write_text("[package]\nname = 'gc'\n", encoding="utf-8")
        subprocess.run(["git", "add", "Cargo.toml"], cwd=str(git_repo), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(git_repo), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        # Create 2 conductor tracks (1 READY, 1 DONE)
        tracks_dir = git_repo / "conductor" / "tracks"
        (tracks_dir / "track_01").mkdir(parents=True, exist_ok=True)
        (tracks_dir / "track_01" / "metadata.json").write_text('{"status": "READY"}', encoding="utf-8")
        (tracks_dir / "track_02").mkdir(parents=True, exist_ok=True)
        (tracks_dir / "track_02" / "metadata.json").write_text('{"status": "DONE"}', encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(git_repo), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        subprocess.run(["git", "commit", "-m", "add tracks"], cwd=str(git_repo), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        res = self.k.map_repo(str(git_repo))
        self.assertTrue(res.payload.get("exists"))
        git_info = res.payload.get("git", {})
        self.assertIsNotNone(git_info.get("head"))
        self.assertFalse(git_info.get("dirty"))

        # Add dirty file
        (git_repo / "dirty.txt").write_text("modified", encoding="utf-8")
        res_dirty = self.k.map_repo(str(git_repo))
        self.assertTrue(res_dirty.payload.get("git", {}).get("dirty"))

        conductor_info = res.payload.get("conductor", {})
        self.assertEqual(conductor_info.get("tracks"), 2)
        self.assertEqual(conductor_info.get("ready"), 1)

    def test_kernel_patterns_auto_derivation_multiple_extensions(self):
        """Verifies collecting multiple kernel extensions and directories in sorted order."""
        multi_repo = self.root / "multi_kernel_repo"
        multi_repo.mkdir()
        (multi_repo / "Cargo.toml").write_text("[package]\nname = 'multi'\n", encoding="utf-8")
        src_dir = multi_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn f() {}\n", encoding="utf-8")
        (src_dir / "op.hip").write_text("// hip\n", encoding="utf-8")
        (src_dir / "op.cuh").write_text("// cuh\n", encoding="utf-8")
        (src_dir / "op.cu").write_text("// cu\n", encoding="utf-8")
        k_dir = src_dir / "cuda_kernels"
        k_dir.mkdir()
        (k_dir / "impl.cu").write_text("// impl\n", encoding="utf-8")

        res = self.k.map_repo(str(multi_repo))
        self.assertTrue(res.payload.get("exists"))
        self.assertEqual(
            res.payload.get("kernel_patterns_suggested"),
            "*.cu,*.cuh,*.hip,cuda_kernels/*",
        )

    def test_registry_add_kernel_patterns_fallback_and_override(self):
        """Tests that registry add defaults to suggested patterns when not passed, and explicit flag overrides."""
        import argparse
        from grounded_kernel.cli import main as cli_main
        from grounded_kernel.registry import RepoRegistry

        reg_file = self.root / "test_reg.json"
        target_repo = self.root / "reg_test_repo"
        target_repo.mkdir()
        (target_repo / "Cargo.toml").write_text("[package]\nname = 'rt'\n", encoding="utf-8")
        src_dir = target_repo / "src"
        src_dir.mkdir()
        (src_dir / "lib.rs").write_text("pub fn f() {}\n", encoding="utf-8")
        k_dir = src_dir / "hip_kernels"
        k_dir.mkdir()
        (k_dir / "op.hip").write_text("// hip\n", encoding="utf-8")

        old_reg = os.environ.get("GKH_REGISTRY_PATH")
        try:
            os.environ["GKH_REGISTRY_PATH"] = str(reg_file)

            # 1. Add without --kernel-patterns -> auto-selects suggested
            ret = cli_main(["registry", "add", "auto_repo", str(target_repo)])
            self.assertEqual(ret, 0)
            reg = RepoRegistry(reg_file)
            entry = reg.get("auto_repo")
            self.assertEqual(entry.get("kernel_patterns"), ["*.hip", "hip_kernels/*"])

            # 2. Add with explicit --kernel-patterns -> explicit override wins
            ret = cli_main(["registry", "add", "override_repo", str(target_repo), "--kernel-patterns", "*.cpp,*.cu,custom/*"])
            self.assertEqual(ret, 0)
            reg = RepoRegistry(reg_file)
            entry_override = reg.get("override_repo")
            self.assertEqual(entry_override.get("kernel_patterns"), ["*.cpp", "*.cu", "custom/*"])
        finally:
            if old_reg is not None:
                os.environ["GKH_REGISTRY_PATH"] = old_reg
            else:
                os.environ.pop("GKH_REGISTRY_PATH", None)

    def test_discover_calibration_pairs_honest_unknown_when_no_candidates(self):
        """Spec requirement 4: Assert honest UNKNOWN / empty when repo has no fix-commits touching kernel patterns."""
        repo = self.root / "no_fix_repo"
        repo.mkdir()
        k_dir = repo / "hip_kernels"
        k_dir.mkdir()
        (k_dir / "kernel.hip").write_text("// kernel\n", encoding="utf-8")

        # Initialize git repo with commits that are NOT fixes
        subprocess.check_call(["git", "init", "-b", "main"], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "add", "."], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "commit", "-m", "feat: initial kernel implementation"], cwd=str(repo), stdout=subprocess.DEVNULL)

        # Second commit touching non-kernel file
        (repo / "README.md").write_text("docs\n", encoding="utf-8")
        subprocess.check_call(["git", "add", "README.md"], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "commit", "-m", "fix(docs): fix typo in readme"], cwd=str(repo), stdout=subprocess.DEVNULL)

        res = self.k.discover_calibration_pairs(str(repo), limit=10)
        self.assertEqual(res.payload.get("status"), "UNKNOWN")
        self.assertEqual(res.payload.get("count"), 0)
        self.assertEqual(res.payload.get("candidate_pairs"), [])
        self.assertIn("No fix commits touching kernel patterns", res.payload.get("reason", ""))

    def test_discover_calibration_pairs_synthetic_git_history(self):
        """Tests that discover_calibration_pairs correctly pairs fix-commit touching kernel patterns with its parent."""
        repo = self.root / "synth_kernel_repo"
        repo.mkdir()
        k_dir = repo / "hip_kernels"
        k_dir.mkdir()
        kernel_file = k_dir / "flash_attn.hip"
        kernel_file.write_text("// broken kernel logic\n", encoding="utf-8")

        subprocess.check_call(["git", "init", "-b", "main"], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "add", "."], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "commit", "-m", "feat: initial commit with broken kernel"], cwd=str(repo), stdout=subprocess.DEVNULL)
        broken_hash = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo)).decode("utf-8").strip()

        # Commit fix touching kernel
        kernel_file.write_text("// fixed kernel logic\n", encoding="utf-8")
        subprocess.check_call(["git", "add", "hip_kernels/flash_attn.hip"], cwd=str(repo), stdout=subprocess.DEVNULL)
        subprocess.check_call(["git", "commit", "-m", "fix(hip): fix stride transpose bug in flash attention kernel"], cwd=str(repo), stdout=subprocess.DEVNULL)
        fix_hash = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo)).decode("utf-8").strip()

        res = self.k.discover_calibration_pairs(str(repo), limit=10)
        self.assertEqual(res.payload.get("status"), "FOUND")
        self.assertEqual(res.payload.get("count"), 1)
        pairs = res.payload.get("candidate_pairs", [])
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["known_good_commit"], fix_hash)
        self.assertEqual(pairs[0]["known_bad_commit"], broken_hash)
        self.assertEqual(pairs[0]["kernel_files_touched"], ["hip_kernels/flash_attn.hip"])

    def test_discover_calibration_pairs_llama_rs_ground_truth(self):
        """Real regression test against llama-rs git history: surfaces c033ddf9 / 6bd9f44 pair."""
        llama_path = Path("/home/feanor/Projects/llama-rs")
        if not llama_path.exists():
            self.skipTest("/home/feanor/Projects/llama-rs not present")

        res = self.k.discover_calibration_pairs(str(llama_path), limit=150)
        self.assertEqual(res.payload.get("status"), "FOUND")
        pairs = res.payload.get("candidate_pairs", [])
        self.assertGreater(len(pairs), 0)

        # Check for known ground-truth pair c033ddf / 6bd9f44
        found = False
        for p in pairs:
            if p["known_good_commit"].startswith("6bd9f44") and p["known_bad_commit"].startswith("c033ddf"):
                found = True
                self.assertIn("src/hip_kernels/flash_attn_ext.cpp", p["kernel_files_touched"])
                self.assertIn("src/hip_kernels/flash_attn_split.cpp", p["kernel_files_touched"])
                break
        self.assertTrue(found, f"Expected pair 6bd9f44/c033ddf not found among mined pairs: {pairs}")


if __name__ == "__main__":
    unittest.main()
