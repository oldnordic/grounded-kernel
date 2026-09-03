"""Regression tests: test isolation from the global evolution DB.

Live evidence (gkh-rust phase2d, 2026-09-02): tests/test_kernel.py seeded
toy-campaign organisms (calc.py fixtures) into the GLOBAL production lineage
DB (~/.atheneum/evolution_log.db) because EvolutionaryLog() defaults to the
home directory when no db_path is given (learning_log.py). Those toy
organisms then poisoned lineage recall for real campaigns.

- Static guard: no test file may construct EvolutionaryLog without an
  explicit db_path argument.
- Behavioral guard: constructing EvolutionaryLog with an explicit tmp path
  must not create or touch the default global location.
"""

import ast
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grounded_kernel.evolution.learning_log import EvolutionaryLog

TESTS_DIR = Path(__file__).parent


class TestNoUngroundedEvolutionaryLogInTests(unittest.TestCase):
    def test_no_test_constructs_evolutionary_log_without_db_path(self):
        """Every EvolutionaryLog(...) call in tests/ must pass an explicit
        db_path (positional or keyword) — never the home-directory default."""
        offenders = []
        for test_file in sorted(TESTS_DIR.glob("test_*.py")):
            if test_file.name == Path(__file__).name:
                continue
            tree = ast.parse(test_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = None
                if isinstance(func, ast.Name):
                    name = func.id
                elif isinstance(func, ast.Attribute):
                    name = func.attr
                if name != "EvolutionaryLog":
                    continue
                has_path = bool(node.args) or any(kw.arg == "db_path" for kw in node.keywords)
                if not has_path:
                    offenders.append(f"{test_file.name}:{node.lineno}")
        self.assertEqual(
            offenders,
            [],
            "EvolutionaryLog constructed without db_path (would write to the "
            "global ~/.atheneum/evolution_log.db): " + ", ".join(offenders),
        )


class TestExplicitDbPathDoesNotTouchGlobalDefault(unittest.TestCase):
    def test_explicit_tmp_db_path_leaves_default_location_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            default_db = fake_home / ".atheneum" / "evolution_log.db"
            with mock.patch.dict("os.environ", {"HOME": str(fake_home)}):
                log = EvolutionaryLog(tmp_path / "isolated" / "evo.db")
                log.add_organism(__import__("grounded_kernel.evolution.learning_log", fromlist=["EpisodeOrganism"]).EpisodeOrganism(task_id="t-iso", iteration=1))
                self.assertTrue((tmp_path / "isolated" / "evo.db").exists())
                self.assertFalse(
                    default_db.exists(),
                    "EvolutionaryLog with an explicit db_path must not create the global default DB",
                )


if __name__ == "__main__":
    unittest.main()
