import unittest
from pathlib import Path


class TestLocalHooksConfig(unittest.TestCase):
    def test_lefthook_runs_same_core_gates_as_ci(self):
        config = Path("lefthook.yml")

        self.assertTrue(config.exists(), "lefthook.yml must be versioned at repo root")
        text = config.read_text(encoding="utf-8")
        self.assertIn("uv run python scripts/banned_patterns_lint.py", text)
        self.assertIn("uv run python -m unittest discover -s tests", text)
        self.assertIn("scripts/verify-wiring.sh", text)


if __name__ == "__main__":
    unittest.main()
