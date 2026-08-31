import unittest
import tempfile
import subprocess
from pathlib import Path
from grounded_kernel.worktree_manager import EphemeralWorktreeManager

class TestEphemeralWorktreeManager(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmpdir.name) / "main_repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)

        subprocess.run(["git", "init", "-b", "main"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "GKH Test"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "test@gkh.org"], cwd=self.repo_dir, check=True)

        (self.repo_dir / "file.txt").write_text("initial content\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.repo_dir, check=True)

        self.manager = EphemeralWorktreeManager(repo_root=str(self.repo_dir))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_ephemeral_worktree_lease_lifecycle(self):
        session_id = "test-session-123"
        with self.manager.lease(session_id) as wt_path:
            self.assertTrue(Path(wt_path).exists())
            self.assertTrue((Path(wt_path) / "file.txt").exists())
            # Mutate inside worktree
            (Path(wt_path) / "mutation.txt").write_text("candidate\n", encoding="utf-8")

        # After exiting context, worktree must be removed
        self.assertFalse(Path(wt_path).exists())

    def test_scavenge_stale_worktrees(self):
        wt_path = self.manager.create_worktree("stale-session")
        self.assertTrue(Path(wt_path).exists())
        
        # Scavenger cleans it up
        cleaned = self.manager.scavenge_stale_worktrees()
        self.assertIn("stale-session", cleaned)
        self.assertFalse(Path(wt_path).exists())

if __name__ == "__main__":
    unittest.main()
