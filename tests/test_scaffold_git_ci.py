"""Tests for GKH Scaffold, GitOps, CI Verbs & Navigate Fallback (gkh_scaffold_git_ci_verbs)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.kernel import connect, Kernel, VERBS
from grounded_kernel.registry import RepoRegistry, get_registry_path
from grounded_kernel.efficiency import EfficiencyReceipt, format_efficiency_report


class TestScaffoldGitCIVerbs(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="test_scaffold_git_ci_")
        self.workspace = Path(self.tmpdir) / "workspace"
        self.workspace.mkdir(parents=True)
        self.ath_db = Path(self.tmpdir) / "test_atheneum.db"
        self.ath_db.touch()
        self.reg_file = Path(self.tmpdir) / "registry.json"
        self.registry = RepoRegistry(self.reg_file)
        # git commits need an identity; CI runners and scratch HOMEs have no
        # ~/.gitconfig. Provide one via the environment (inherited by the
        # kernel's receipts layer and direct subprocess calls) instead of
        # touching global git config.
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
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_kernel(self):
        with patch("grounded_kernel.plugins.scaffold.get_registry_path", return_value=self.reg_file, create=True), \
             patch("grounded_kernel.plugins.gitops.get_registry_path", return_value=self.reg_file, create=True), \
             patch("grounded_kernel.plugins.ci.get_registry_path", return_value=self.reg_file, create=True), \
             patch("grounded_kernel.registry.get_registry_path", return_value=self.reg_file):
            k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        return k

    def test_scaffold_python_creates_and_registers(self):
        """FR1: k.scaffold creates python project, git init, manifest, README, fail-first test, registers."""
        k = self._make_kernel()
        target_path = self.workspace / "demo_py_proj"

        with patch("grounded_kernel.plugins.scaffold.get_registry_path", return_value=self.reg_file, create=True), \
             patch("grounded_kernel.registry.get_registry_path", return_value=self.reg_file):
            resp = k.scaffold(
                name="demo_py_proj",
                path=str(target_path),
                lang="python",
                purpose="Demo python microservice",
            )

        self.assertTrue(resp.payload.get("available"))
        self.assertTrue(target_path.exists())
        self.assertTrue((target_path / ".git").exists())
        self.assertTrue((target_path / "pyproject.toml").exists())
        self.assertTrue((target_path / "README.md").exists())
        self.assertTrue((target_path / "tests").exists())
        self.assertTrue((target_path / "tests" / "test_initial.py").exists())

        # README must have title + purpose, NO placeholder prose
        readme_content = (target_path / "README.md").read_text(encoding="utf-8")
        self.assertIn("demo_py_proj", readme_content)
        self.assertIn("Demo python microservice", readme_content)
        self.assertNotIn("TODO", readme_content)
        self.assertNotIn("placeholder", readme_content.lower())

        # Registry check
        reg_entry = self.registry.get("demo_py_proj")
        self.assertEqual(reg_entry["name"], "demo_py_proj")
        self.assertEqual(Path(reg_entry["path"]).resolve(), target_path.resolve())

        # Repomap proof returned
        self.assertIn("repomap", resp.payload)
        repomap_langs = resp.payload["repomap"].get("languages", [])
        self.assertTrue(any(item.get("lang") == "Python" for item in repomap_langs))

    def test_scaffold_refuses_nonempty_directory(self):
        """FR1: k.scaffold refuses non-empty directory."""
        k = self._make_kernel()
        target_path = self.workspace / "existing_dir"
        target_path.mkdir(parents=True)
        (target_path / "file.txt").write_text("existing content", encoding="utf-8")

        with patch("grounded_kernel.plugins.scaffold.get_registry_path", return_value=self.reg_file, create=True):
            resp = k.scaffold(
                name="existing_proj",
                path=str(target_path),
                lang="python",
            )

        self.assertFalse(resp.payload.get("available"))
        self.assertIn("refuse", resp.payload.get("error", "").lower())

    def test_scaffold_rust_creates_cargo_toml(self):
        """FR1: k.scaffold creates rust project with Cargo.toml and fail-first test."""
        k = self._make_kernel()
        target_path = self.workspace / "demo_rs_proj"

        with patch("grounded_kernel.plugins.scaffold.get_registry_path", return_value=self.reg_file, create=True), \
             patch("grounded_kernel.registry.get_registry_path", return_value=self.reg_file):
            resp = k.scaffold(
                name="demo_rs_proj",
                path=str(target_path),
                lang="rust",
                purpose="Demo rust engine",
            )

        self.assertTrue(resp.payload.get("available"))
        self.assertTrue((target_path / "Cargo.toml").exists())
        self.assertTrue((target_path / "tests" / "test_initial.rs").exists())
        cargo_content = (target_path / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('name = "demo_rs_proj"', cargo_content)

    def test_git_status_diff_log_read_verbs(self):
        """FR2: k.git_status, k.git_diff, k.git_log provide read-only receipted state."""
        k = self._make_kernel()
        target_path = self.workspace / "git_read_repo"
        target_path.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=str(target_path), capture_output=True, check=True)
        (target_path / "main.py").write_text("print('hello')\n", encoding="utf-8")
        subprocess.run(["git", "add", "main.py"], cwd=str(target_path), capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(target_path), capture_output=True, check=True)

        # Make an edit
        (target_path / "main.py").write_text("print('hello world')\n", encoding="utf-8")

        status_resp = k.git_status(path=str(target_path))
        self.assertTrue(status_resp.payload.get("available"))
        self.assertIn("main.py", status_resp.payload.get("status", ""))

        diff_resp = k.git_diff(path=str(target_path))
        self.assertTrue(diff_resp.payload.get("available"))
        self.assertIn("+print('hello world')", diff_resp.payload.get("diff", ""))

        log_resp = k.git_log(path=str(target_path), limit=5)
        self.assertTrue(log_resp.payload.get("available"))
        self.assertIn("Initial commit", log_resp.payload.get("log", ""))

    def test_git_commit_guardrails_unregistered_refusal(self):
        """FR2: k.git_commit refuses commit outside registered repo or campaign worktree."""
        k = self._make_kernel()
        unreg_path = self.workspace / "unreg_repo"
        unreg_path.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=str(unreg_path), capture_output=True, check=True)
        (unreg_path / "sample.py").write_text("x = 1\n", encoding="utf-8")

        with patch("grounded_kernel.plugins.gitops.get_registry_path", return_value=self.reg_file, create=True):
            resp = k.git_commit(path=str(unreg_path), message="Add sample")

        self.assertFalse(resp.payload.get("available"))
        self.assertIn("refused", resp.payload.get("error", "").lower())
        self.assertIn("not a registered", resp.payload.get("error", "").lower())

    def test_git_commit_guardrails_banned_pattern_refusal(self):
        """FR2: k.git_commit refuses staged changes containing banned patterns."""
        k = self._make_kernel()
        reg_path = self.workspace / "reg_repo"
        reg_path.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=str(reg_path), capture_output=True, check=True)
        self.registry.add("reg_repo", reg_path)

        # Stage file with banned pattern
        (reg_path / "feature.py").write_text("def solve():\n    # " + "TODO" + ": implement later\n    pass\n", encoding="utf-8")
        subprocess.run(["git", "add", "feature.py"], cwd=str(reg_path), capture_output=True, check=True)

        with patch("grounded_kernel.plugins.gitops.get_registry_path", return_value=self.reg_file, create=True):
            resp = k.git_commit(path=str(reg_path), message="Add stub feature")

        self.assertFalse(resp.payload.get("available"))
        self.assertIn("banned pattern", resp.payload.get("error", "").lower())

    def test_git_commit_enforces_gkh_prefix_and_returns_proof(self):
        """FR2: k.git_commit enforces gkh: prefix and returns log + status proof."""
        k = self._make_kernel()
        reg_path = self.workspace / "clean_repo"
        reg_path.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=str(reg_path), capture_output=True, check=True)
        self.registry.add("clean_repo", reg_path)

        (reg_path / "math_mod.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

        with patch("grounded_kernel.plugins.gitops.get_registry_path", return_value=self.reg_file, create=True):
            resp = k.git_commit(path=str(reg_path), message="implement addition logic")

        self.assertTrue(resp.payload.get("available"))
        self.assertIn("commit_hash", resp.payload)
        self.assertIn("gkh: implement addition logic", resp.payload.get("message", ""))
        self.assertIn("proof_log", resp.payload)
        self.assertIn("proof_status", resp.payload)

    def test_no_push_verb_exists(self):
        """FR2: Confirm no push verb exists on kernel or in VERBS catalog."""
        k = self._make_kernel()
        self.assertNotIn("git_push", dir(k))
        self.assertNotIn("push", dir(k))
        for verb_name, desc in VERBS.items():
            self.assertNotIn("push", verb_name.lower())
            self.assertNotIn("pushing", desc.lower())

    def test_ci_digest_runs_and_compacts(self):
        """FR3: k.ci runs verify_cmd, captures full log, returns compact digest."""
        k = self._make_kernel()
        reg_path = self.workspace / "ci_repo"
        reg_path.mkdir(parents=True)
        self.registry.add("ci_repo", reg_path, verify_cmd="python3 -m unittest test_ci.py")

        # Authored simple passing unittest
        (reg_path / "test_ci.py").write_text(
            "import unittest\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertEqual(1+1, 2)\n"
            "if __name__ == '__main__': unittest.main()\n",
            encoding="utf-8"
        )

        with patch("grounded_kernel.plugins.ci.get_registry_path", return_value=self.reg_file, create=True):
            resp = k.ci(path=str(reg_path), budget=400)

        self.assertTrue(resp.payload.get("available"))
        self.assertEqual(resp.payload.get("verdict"), "pass")
        self.assertEqual(resp.payload.get("passed_tests"), 1)
        self.assertEqual(resp.payload.get("failed_tests"), 0)
        self.assertTrue(Path(resp.payload.get("log_path", "")).exists())

    def test_navigate_fallback_to_search_and_neighbors(self):
        """Part B: k.navigate falls back to search + neighbors when CLI navigate has 0 entry points."""
        k = self._make_kernel()

        mock_nav_empty = json.dumps({
            "query": "router_concept",
            "entry_points": [],
            "subgraphs": []
        })

        mock_search_hits = json.dumps({
            "results": [
                {"id": 501, "kind": "Concept", "name": "router_concept", "score": 0.9}
            ]
        })

        mock_neighbors_hit = json.dumps({
            "depth": 1,
            "entry": {"id": 501, "kind": "Concept", "name": "router_concept", "data": {"body": "Router details"}},
            "entities": [
                {"id": 501, "kind": "Concept", "name": "router_concept", "data": {"body": "Router details"}},
                {"id": 502, "kind": "Decision", "name": "Trie decision", "data": {"body": "Trie decision body"}}
            ],
            "edges": [
                {"id": 99, "source": 501, "target": 502, "relation": "led_to"}
            ]
        })

        def fake_run(cmd, receipts=None):
            cmd_str = " ".join(str(c) for c in cmd)
            if "atheneum navigate" in cmd_str:
                return MagicMock(returncode=0, stdout=mock_nav_empty, stderr="")
            elif "atheneum search" in cmd_str:
                return MagicMock(returncode=0, stdout=mock_search_hits, stderr="")
            elif "atheneum neighbors" in cmd_str:
                return MagicMock(returncode=0, stdout=mock_neighbors_hit, stderr="")
            return MagicMock(returncode=0, stdout="{}", stderr="")

        with patch.object(k, "_run", side_effect=fake_run):
            resp = k.navigate(query="router_concept", depth=1, k=2)

            self.assertTrue(resp.payload.get("available"))
            self.assertEqual(resp.payload.get("entry_source"), "search-fallback")
            self.assertEqual(len(resp.payload.get("subgraphs", [])), 1)
            self.assertEqual(len(resp.payload["subgraphs"][0]["nodes"]), 2)

    def test_navigate_double_miss_honest_abstain(self):
        """Part B: k.navigate honestly abstains when both navigate and search return 0 hits."""
        k = self._make_kernel()

        mock_empty = json.dumps({"entry_points": [], "subgraphs": [], "results": []})

        with patch.object(k, "_run", return_value=MagicMock(returncode=0, stdout=mock_empty, stderr="")):
            resp = k.navigate(query="nothing_here")

            self.assertFalse(resp.payload.get("available"))
            self.assertIn("routes_suggested", resp.payload)

    def test_verbs_catalog_leanness(self):
        """Leanness check: VERBS catalog entries ≤ 120 chars, new entries ≤ 12 lines."""
        for name in ["scaffold", "git_status", "git_diff", "git_log", "git_commit", "ci"]:
            self.assertIn(name, VERBS)
            line = VERBS[name]
            self.assertLessEqual(len(line), 120, f"VERBS['{name}'] is too long ({len(line)} chars > 120): {line}")

    def test_efficiency_receipt_verb_family_telemetry(self):
        """FR4: EfficiencyReceipt tracks per-verb telemetry."""
        receipt = EfficiencyReceipt(
            campaign_id="test_camp",
            verb_calls={"scaffold": 1, "git_status": 2, "ci": 1},
        )
        data = receipt.to_dict()
        self.assertEqual(data["verb_calls"]["scaffold"], 1)
        self.assertEqual(data["verb_calls"]["git_status"], 2)

        rep = format_efficiency_report(receipt)
        self.assertIn("=== VERB USAGE TELEMETRY ===", rep)
        self.assertIn("scaffold", rep)


if __name__ == "__main__":
    unittest.main()
