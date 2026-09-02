"""Unit tests for GKH Evolutionary Self-Refining Architecture."""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent


class TestEvolution(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_evo.db"
        self.fts_path = Path(self.tmp_dir.name) / "test_fts.db"
        self.evo_log = EvolutionaryLog(self.db_path)
        self.log_store = LogStore(self.fts_path)
        self.novelty = NoveltyJudge(stagnation_threshold=0.90)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_organism_fitness(self):
        org = EpisodeOrganism(reproduction_passed=True, patch_diff="--- a\n+++ b\n")
        fitness = org.compute_fitness(tests_passed=1, total_tests=1)
        # 0.3 (repro) + 0.3 (patch) + 0.4 (1/1 tests) = 1.0
        self.assertEqual(fitness, 1.0)

        org2 = EpisodeOrganism(reproduction_passed=False, patch_diff="")
        fitness2 = org2.compute_fitness(tests_passed=0, total_tests=1)
        self.assertEqual(fitness2, 0.0)

    def test_lineage_and_view(self):
        # Insert generation 1
        org1 = EpisodeOrganism(
            task_id="test-task-1",
            iteration=1,
            reproduction_code="print('repro')",
            reproduction_passed=True,
            target_files=["sympy/core/sym.py"],
            fitness=0.3,
            status="failed",
            reflection="Tried modifying core, but wrong module.",
        )
        self.evo_log.add_organism(org1)

        # Insert generation 2 as child of org1
        org2 = EpisodeOrganism(
            parent_id=org1.id,
            task_id="test-task-1",
            iteration=2,
            target_files=["sympy/matrices/common.py"],
            fitness=0.7,
            status="failed",
            reflection="Correct file, but shape mismatch.",
        )
        self.evo_log.add_organism(org2)

        # Verify lineage
        lineage = self.evo_log.get_lineage(org2.id)
        self.assertEqual(len(lineage), 2)
        self.assertEqual(lineage[0].id, org2.id)
        self.assertEqual(lineage[1].id, org1.id)

        # Verify LearningLogView
        view = LearningLogView(self.evo_log)
        rendered = view.render_context("test-task-1")
        self.assertIn("PROVEN REPRODUCTION SCRIPT", rendered)
        self.assertIn("sympy/core/sym.py", rendered)
        self.assertIn("ANTI-PATTERNS", rendered)

    def test_novelty_judge(self):
        diff_a = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-x = 1\n+x = 2"
        diff_b = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-x = 1\n+x = 2"
        diff_c = "--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-y = 10\n+y = 20"

        stagnant, sim, match = self.novelty.is_stagnant(diff_b, [diff_a])
        self.assertTrue(stagnant)
        self.assertGreaterEqual(sim, 0.95)

        stagnant2, sim2, _ = self.novelty.is_stagnant(diff_c, [diff_a])
        self.assertFalse(stagnant2)

    def test_novelty_judge_threshold_boundary(self):
        # Base diff and two variants: one ~88% similar (below the 0.90
        # threshold, should NOT be flagged stagnant), one ~93% similar
        # (above threshold, should be flagged).
        base = (
            "--- a/sympy/matrices/common.py\n+++ b/sympy/matrices/common.py\n"
            "@@ -360,7 +360,7 @@ class MatrixCommon:\n"
            "     def hstack(cls, *args):\n"
            "         if len(args) == 0:\n"
            "             return cls._new()\n"
            "-        kls = type(args[0])\n"
            "+        kls_new = type(args[0])\n"
            "         return reduce(kls_new.row_join, args)"
        )
        above_threshold = base + ("\n# padding line " * 3)  # ~0.927 ratio, ABOVE 0.90 -> stagnant
        below_threshold = base + ("\n# padding line " * 5)  # ~0.883 ratio, BELOW 0.90 -> not stagnant

        stagnant_hi, sim_hi, _ = self.novelty.is_stagnant(above_threshold, [base])
        self.assertTrue(stagnant_hi, f"expected stagnant at sim={sim_hi}")
        self.assertGreaterEqual(sim_hi, 0.90)

        stagnant_lo, sim_lo, _ = self.novelty.is_stagnant(below_threshold, [base])
        self.assertFalse(stagnant_lo, f"expected NOT stagnant at sim={sim_lo}")
        self.assertLess(sim_lo, 0.90)
        self.assertGreaterEqual(sim_lo, 0.80)  # confirms it's genuinely in the near-duplicate band, not trivially different

    def test_novelty_judge_truncates_pathologically_large_diffs(self):
        # A real campaign has stored patch_diff values up to 3.8MB (a separate
        # upstream bug - patch_diff should be a small unified diff, not full
        # file content). difflib.SequenceMatcher on megabyte-scale near-duplicate
        # text is pathologically slow; without a size guard this hung the live
        # orchestrator for 15-30+ minutes with zero log output (found live via
        # py-spy, 2026-08-27). Behavioral proof of truncation, not a timing
        # assertion: two strings identical for the first 10 chars and wildly
        # different after must compare as identical when max_chars=10.
        a = "x" * 10 + "AAAA... very different tail" * 10_000
        b = "x" * 10 + "ZZZZ... completely different tail" * 10_000
        sim = self.novelty.calculate_similarity(a, b, max_chars=10)
        self.assertEqual(sim, 1.0, "inputs must be truncated to max_chars before comparison")

    def test_learning_log_view_lineage_scoping(self):
        # Two independent lineages for the same task. Lineage B's only
        # organism has higher fitness than lineage A's, but render_context
        # scoped to lineage A's current_parent_id must not pull in B's data.
        a_root = EpisodeOrganism(
            task_id="scoped-task", iteration=1, target_files=["a_file.py"],
            fitness=0.3, status="failed",
        )
        self.evo_log.add_organism(a_root)

        b_root = EpisodeOrganism(
            task_id="scoped-task", iteration=1, target_files=["b_file.py"],
            fitness=0.9, status="failed",
        )
        self.evo_log.add_organism(b_root)

        view = LearningLogView(self.evo_log)
        rendered = view.render_context("scoped-task", current_parent_id=a_root.id)
        self.assertIn("a_file.py", rendered)
        self.assertNotIn("b_file.py", rendered)

    def test_log_store_fts(self):
        self.log_store.insert_trace(
            session_id="s1",
            task_id="task-sympy-1",
            turn=1,
            command="uv run --python 3.9 python repro.py",
            stdout_sample="Matrix dimension mismatch: expected (0, 0), got (1, 1)",
            diff_sample="--- a/common.py\n+++ b/common.py",
        )

        results = self.log_store.search_traces("dimension mismatch", limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["task_id"], "task-sympy-1")
        self.assertIn("uv run", results[0]["command"])

    def test_render_context_includes_failure_content(self):
        # FIX 1: render_context must include the most recent failed organism's
        # test_output tail and patch_diff.
        failed_org = EpisodeOrganism(
            task_id="task-fail-1",
            iteration=1,
            test_output="AssertionError: matrix determinant mismatch expected 0 got 5",
            patch_diff="--- a/sympy/matrices/dense.py\n+++ b/sympy/matrices/dense.py\n@@ -10 +10 @@\n-return 0\n+return 5",
            fitness=0.3,
            status="failed",
            reflection="Tests failed (0/1).",
        )
        self.evo_log.add_organism(failed_org)

        view = LearningLogView(self.evo_log)
        rendered = view.render_context("task-fail-1")
        self.assertIn("MOST RECENT TEST FAILURE OUTPUT", rendered)
        self.assertIn("matrix determinant mismatch", rendered)
        self.assertIn("MOST RECENT FAILED PATCH", rendered)
        self.assertIn("--- a/sympy/matrices/dense.py", rendered)

    def test_extract_failure_reflection(self):
        # FIX 1: Real reflection extracted from test output.
        from grounded_kernel.evolution.supervisor import _extract_failure_reflection

        pytest_out = "FAILED tests/test_core.py::test_eval - AssertionError: assert 1 == 2"
        refl1 = _extract_failure_reflection(pytest_out, 0, 1)
        self.assertIn("FAILED tests/test_core.py::test_eval", refl1)
        self.assertIn("AssertionError", refl1)

        unittest_out = "FAIL: test_sub (tests.test_math.TestMath)\nTypeError: unsupported operand"
        refl2 = _extract_failure_reflection(unittest_out, 0, 1)
        self.assertIn("FAIL: test_sub", refl2)
        self.assertIn("TypeError", refl2)

        empty_out = ""
        refl3 = _extract_failure_reflection(empty_out, 0, 1)
        self.assertIn("No test output captured", refl3)

    def test_supervisor_build_generation_prompt_includes_skills(self):
        # FIX 3(c): generation prompt includes stored skills.
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
        supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
        prompt = supervisor._build_generation_prompt(
            problem_statement="Fix sympy matrix issue",
            generation=1,
            max_generations=3,
            turns_per_gen=4,
            lineage_context="lineage context here",
            skills_context="### [STORED SKILLS AVAILABLE]:\n- `k.run_skill('solve_matrix')` (verified)",
        )
        self.assertIn("REUSABLE SKILLS", prompt)
        self.assertIn("k.run_skill('solve_matrix')", prompt)

    def test_extract_recipe_from_worker_history_and_verify(self):
        # FIX 3(a) & 3(b): recipe extracted from real worker messages, not hardcoded empty args.
        from grounded_kernel.evolution.supervisor import _extract_recipe_from_history
        messages = [
            {"role": "user", "content": "Fix bug"},
            {
                "role": "assistant",
                "content": (
                    "I will patch and test.\n```python\n"
                    "k.patch('sympy/matrices/dense.py', target='return 0', replacement='return 1')\n"
                    "k.exec('pytest tests/test_dense.py')\n"
                    "```\nDONE"
                ),
            },
        ]
        recipe = _extract_recipe_from_history(messages, {"patch", "exec"})
        self.assertEqual(len(recipe), 2)
        self.assertEqual(recipe[0]["verb"], "patch")
        self.assertEqual(recipe[0]["args"]["path"], "sympy/matrices/dense.py")
        self.assertEqual(recipe[0]["args"]["target"], "return 0")
        self.assertEqual(recipe[0]["args"]["replacement"], "return 1")
        self.assertEqual(recipe[1]["verb"], "exec")
        self.assertEqual(recipe[1]["args"]["cmd"], "pytest tests/test_dense.py")

    def test_supervisor_failure_branch_sets_strategy_summary_without_inline_mutation(self):
        # Design change 2026-08-28: self-evolution (ReflectiveMutator) no
        # longer runs inline on every failed/stagnant generation - it was a
        # full extra LLM call per retry whose output only ever fed this one
        # log field, with zero effect on the next attempt. strategy_summary
        # now reuses the deterministic org.reflection already computed for
        # the failure branch - free, real, no LLM round trip mid-campaign.
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
        from unittest.mock import MagicMock, patch

        supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
        mock_kernel = MagicMock()
        mock_kernel._cwd = str(self.tmp_dir.name)
        mock_kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

        worker_result = {
            "status": "max_turns_exhausted",
            "messages": [
                {"role": "assistant", "content": "```python\nk.patch('a.py', target='x', replacement='y')\n```"},
                {"role": "user", "content": "Observation: Traceback (most recent call last):\nKeyError: 'missing'"},
            ],
            "receipts": [],
            "usage": {"total_tokens": 100},
        }

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop", return_value=worker_result):
            res = supervisor.evolve_solution(
                k=mock_kernel,
                task_id="mutator-test-task",
                problem_statement="Fix missing key bug",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (False, 0, 1, "KeyError: 'missing'"),
            )

        pop = self.evo_log.get_task_population("mutator-test-task")
        self.assertEqual(len(pop), 1)
        org = pop[0]
        # strategy_summary should not be the generic "Generation 1 attempt"
        self.assertNotEqual(org.strategy_summary, "Generation 1 attempt")
        # reflection should contain real failure reflection, not the generic template
        self.assertIn("KeyError", org.reflection)
        # strategy_summary reuses the same real reflection - no separate
        # mutator LLM call, no "Mutated strategy:"/"Fallback"/"Mutation error" text.
        self.assertEqual(org.strategy_summary, org.reflection)

    def test_evolve_solution_carries_escalated_max_tokens_to_next_generation(self):
        # C5: within a single evolve_solution campaign, a generation that
        # escalated its LLM budget (length-truncation growth in driver.py)
        # must hand that budget to the NEXT generation's run_agent_loop call
        # instead of every generation re-learning it from GKH_LLM_MAX_TOKENS.
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
        from unittest.mock import MagicMock, patch

        supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
        mock_kernel = MagicMock()
        mock_kernel._cwd = str(self.tmp_dir.name)
        mock_kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

        max_tokens_seen = []

        def fake_agent_loop(**kwargs):
            max_tokens_seen.append(kwargs.get("max_tokens"))
            return {
                "status": "max_turns_exhausted",
                "messages": [],
                "receipts": [],
                "usage": {"total_tokens": 50},
                "max_tokens": 4096,
            }

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop", side_effect=fake_agent_loop):
            supervisor.evolve_solution(
                k=mock_kernel,
                task_id="budget-inherit-task",
                problem_statement="Fix the bug",
                max_generations=2,
                turns_per_generation=2,
                verify_fn=lambda: (False, 0, 1, "still failing"),
                initial_max_tokens=None,
            )

        self.assertEqual(len(max_tokens_seen), 2)
        self.assertIsNone(max_tokens_seen[0], "first generation should honor an unset initial_max_tokens (driver default)")
        self.assertEqual(max_tokens_seen[1], 4096, f"second generation did not inherit generation 1's escalated budget: {max_tokens_seen}")

    def test_mutator_strips_thought_tags_and_parses_json_codeblock(self):
        # FIX 2: ReflectiveMutator must strip <thought> tags containing curly braces and parse ```json
        from unittest.mock import patch
        from grounded_kernel.evolution.miner import TrajectorySummary
        from grounded_kernel.evolution.mutator import ReflectiveMutator

        thought_wrapped_llm_response = (
            "<thought>\n"
            "The previous attempt failed because args was {'empty': True}.\n"
            "We should update the recipe to use real arguments: {key: value}.\n"
            "</thought>\n"
            "```json\n"
            "{\n"
            '  "reflection": "Fixed arguments by extracting real values",\n'
            '  "improved_recipe": [\n'
            '    {"verb": "patch", "args": {"path": "src/core.py", "target": "a", "replacement": "b"}}\n'
            "  ]\n"
            "}\n"
            "```"
        )

        trajectory = TrajectorySummary(
            task="Fix core issue",
            steps=[],
            status="failed",
            failure_point=None,
            root_cause_hint="missing target",
        )

        with patch("grounded_kernel.evolution.mutator.complete", return_value=(thought_wrapped_llm_response, None, None)):
            candidate = ReflectiveMutator.mutate_skill_recipe(
                skill_name="solve_core",
                current_recipe=[{"verb": "patch", "args": {}}],
                trajectory=trajectory,
            )

        self.assertNotEqual(candidate.reflection_notes, "Fallback mutation due to LLM error or unparseable response")
        self.assertEqual(candidate.reflection_notes, "Fixed arguments by extracting real values")
        import json
        mutated_recipe = json.loads(candidate.mutated_content)
        self.assertEqual(len(mutated_recipe), 1)
        self.assertEqual(mutated_recipe[0]["args"]["path"], "src/core.py")

    def test_mutate_skill_recipe_grounds_the_model_in_real_verbs(self):
        # Real bug found 2026-08-28 (phase2d_verb_registry, all 5 retest
        # iterations): mutate_skill_recipe's system prompt never listed a
        # single verb, so the model inferred "valid verbs" purely from
        # whatever names appeared in the prior failed recipe's JSON -
        # producing a wrong set missing write/patch entirely, then getting
        # stuck re-deriving the same broken premise every retry. The
        # system prompt sent to the model must ground it in the real
        # MUTATOR-phase verb set (same list driver.py's run_agent_loop
        # already uses), not leave it to hallucinate one.
        from unittest.mock import patch
        from grounded_kernel.evolution.miner import TrajectorySummary
        from grounded_kernel.evolution.mutator import ReflectiveMutator

        trajectory = TrajectorySummary(
            task="Fix core issue",
            steps=[],
            status="failed",
            failure_point=None,
            root_cause_hint="missing target",
        )

        captured_messages = []

        def fake_complete(messages, max_tokens=8192):
            captured_messages.extend(messages)
            return ('{"reflection": "ok", "improved_recipe": []}', None, None)

        with patch("grounded_kernel.evolution.mutator.complete", side_effect=fake_complete):
            ReflectiveMutator.mutate_skill_recipe(
                skill_name="solve_core",
                current_recipe=[{"verb": "patch", "args": {}}],
                trajectory=trajectory,
            )

        system_msg = next(m["content"] for m in captured_messages if m["role"] == "system")
        self.assertIn("k.write(", system_msg)
        self.assertIn("k.patch(", system_msg)
        self.assertIn("k.exec(", system_msg)

    def test_mutator_strips_thought_tags_and_parses_generic_markdown_codeblock(self):
        from unittest.mock import patch
        from grounded_kernel.evolution.miner import TrajectorySummary
        from grounded_kernel.evolution.mutator import ReflectiveMutator

        generic_fenced_response = (
            "<thought>\n"
            "Reasoning with {nested: {objects: 123}}\n"
            "</thought>\n"
            "```\n"
            "{\n"
            '  "reflection": "Parsed from generic markdown fence",\n'
            '  "improved_recipe": [\n'
            '    {"verb": "exec", "args": {"cmd": "pytest"}}\n'
            "  ]\n"
            "}\n"
            "```"
        )

        trajectory = TrajectorySummary(
            task="Fix test",
            steps=[],
            status="failed",
            failure_point=None,
            root_cause_hint="wrong command",
        )

        with patch("grounded_kernel.evolution.mutator.complete", return_value=(generic_fenced_response, None, None)):
            candidate = ReflectiveMutator.mutate_skill_recipe(
                skill_name="solve_exec",
                current_recipe=[],
                trajectory=trajectory,
            )

        self.assertEqual(candidate.reflection_notes, "Parsed from generic markdown fence")
        import json
        mutated_recipe = json.loads(candidate.mutated_content)
        self.assertEqual(len(mutated_recipe), 1)
        self.assertEqual(mutated_recipe[0]["verb"], "exec")

    def test_mutator_strips_thought_tags_from_plugin_mutation(self):
        from unittest.mock import patch
        from grounded_kernel.evolution.miner import TrajectorySummary
        from grounded_kernel.evolution.mutator import ReflectiveMutator

        thought_plugin_response = (
            "<thought>\n"
            "I need to implement get_score() {complexity: O(1)}.\n"
            "</thought>\n"
            "<reflection>Added get_score verb</reflection>\n"
            "```python\n"
            "def manifest():\n"
            "    return {'name': 'scorer', 'purpose': 'score', 'commands': ['get_score']}\n"
            "VERBS = {'get_score': 'get_score(ctx, target)'}\n"
            "def get_score(ctx, target: str, budget: int = 400):\n"
            "    return ctx.respond({'score': 100}, [], budget)\n"
            "```"
        )

        trajectory = TrajectorySummary(task="Score", steps=[], status="failed", failure_point=None, root_cause_hint="add verb")


        with patch("grounded_kernel.evolution.mutator.complete", return_value=(thought_plugin_response, None, None)):
            candidate = ReflectiveMutator.mutate_plugin_code(
                plugin_name="scorer",
                current_code="",
                trajectory=trajectory,
            )

        self.assertTrue(candidate.ast_valid)
        self.assertEqual(candidate.reflection_notes, "Added get_score verb")
        self.assertIn("def get_score", candidate.mutated_content)
        self.assertNotIn("<thought>", candidate.mutated_content)

    def test_supervisor_elitism_restores_best_organism_patch(self):
        # FIX 1: Supervisor must restore best_organism.patch_diff to disk workspace
        import subprocess
        from unittest.mock import patch
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent

        # Create a real git repository in a temp directory
        git_dir = tempfile.mkdtemp()
        try:
            subprocess.run(["git", "init"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=git_dir, check=True, capture_output=True)
            
            calc_file = Path(git_dir) / "calc.py"
            calc_file.write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
            subprocess.run(["git", "add", "calc.py"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "initial"], cwd=git_dir, check=True, capture_output=True)

            supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
            mock_kernel = unittest.mock.MagicMock()
            mock_kernel._cwd = git_dir
            mock_kernel.verbs = {"patch": "patch", "exec": "exec"}

            # Generation 1 produces a winning patch (returns a+b), fitness 0.9 (e.g. 9/10 tests pass)
            # Generation 2 leaves workspace broken (returns 999), fitness 0.1 (e.g. 1/10 tests pass)
            gen_count = 0
            def fake_agent_loop(**kwargs):
                nonlocal gen_count
                gen_count += 1
                if gen_count == 1:
                    calc_file.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
                else:
                    calc_file.write_text("def add(a, b):\n    return 999\n", encoding="utf-8")
                return {"status": "max_turns_exhausted", "messages": [], "receipts": [], "usage": {"total_tokens": 50}}

            def fake_verify():
                if gen_count == 1:
                    return (False, 9, 10, "1 failed")
                else:
                    return (False, 1, 10, "9 failed")

            with patch("grounded_kernel.evolution.supervisor.run_agent_loop", side_effect=fake_agent_loop):
                result = supervisor.evolve_solution(
                    k=mock_kernel,
                    task_id="elitism-test-task",
                    problem_statement="Fix calc.py add function",
                    max_generations=2,
                    turns_per_generation=2,
                    verify_fn=fake_verify,
                )

            # Verification: Generation 1 was best (fitness 0.9 > 0.1).
            # The workspace on disk MUST be restored to Generation 1's patch (return a + b), NOT Generation 2 (return 999).
            current_content = calc_file.read_text(encoding="utf-8")
            self.assertIn("return a + b", current_content)
            self.assertNotIn("return 999", current_content)
        finally:
            import shutil
            shutil.rmtree(git_dir, ignore_errors=True)

    def test_lineage_context_accumulates_discovered_paths_and_queries(self):
        import json
        import subprocess
        from unittest.mock import patch
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent

        git_dir = tempfile.mkdtemp()
        try:
            subprocess.run(["git", "init"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=git_dir, check=True, capture_output=True)

            supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
            mock_kernel = unittest.mock.MagicMock()
            mock_kernel._cwd = git_dir
            mock_kernel.verbs = {"patch": "patch", "exec": "exec", "search": "search", "read": "read", "context": "context"}

            gen_prompts = []

            def fake_agent_loop(**kwargs):
                task_prompt = kwargs.get("task_statement", "")
                gen_prompts.append(task_prompt)
                if len(gen_prompts) == 1:
                    # Generation 1 messages discovering files and running queries
                    messages = [
                        {"role": "system", "content": "System"},
                        {"role": "user", "content": "Fix issue"},
                        {
                            "role": "assistant",
                            "content": "```python\nk.context('Sum')\nk.read('sympy/concrete/summations.py', 1, 50)\n```",
                        },
                        {
                            "role": "user",
                            "content": json.dumps({
                                "path": "sympy/concrete/summations.py",
                                "found": True,
                                "content": "class Sum:\n    pass",
                            }),
                        },
                        {
                            "role": "assistant",
                            "content": "```python\nk.search('def _eval_is_zero')\n```",
                        },
                        {
                            "role": "user",
                            "content": json.dumps({"pattern": "def _eval_is_zero", "match_count": 3}),
                        },
                    ]
                else:
                    messages = []

                return {
                    "status": "max_turns_exhausted",
                    "messages": messages,
                    "receipts": [],
                    "usage": {"total_tokens": 50},
                }

            with patch("grounded_kernel.evolution.supervisor.run_agent_loop", side_effect=fake_agent_loop):
                supervisor.evolve_solution(
                    k=mock_kernel,
                    task_id="lineage-memory-test-task",
                    problem_statement="Fix summation issue in sympy",
                    max_generations=2,
                    turns_per_generation=3,
                    verify_fn=lambda: (False, 0, 1, "test failed"),
                )

            # Gen 1 prompt should NOT have prior discoveries
            self.assertEqual(len(gen_prompts), 2)
            self.assertNotIn("sympy/concrete/summations.py", gen_prompts[0])

            # Gen 2 prompt MUST receive accumulated discovered files and queries in lineage context
            gen_2_prompt = gen_prompts[1]
            self.assertIn("sympy/concrete/summations.py", gen_2_prompt)
            self.assertIn("Sum", gen_2_prompt)
            self.assertIn("def _eval_is_zero", gen_2_prompt)
        finally:
            import shutil
            shutil.rmtree(git_dir, ignore_errors=True)


class TestGenerationPromptPluginDiscovery(unittest.TestCase):
    """Episode prompt must point the model at k.status()/plugin verbs generically —
    no per-plugin hardcoding, so a new plugin needs zero prompt-builder changes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmp_dir.name) / "test_evo.db"
        fts_path = Path(self.tmp_dir.name) / "test_fts.db"
        self.supervisor = SupervisorMetaAgent(
            learning_log=EvolutionaryLog(db_path),
            log_store=LogStore(fts_path),
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_prompt_directs_model_to_plugin_verbs_via_status(self):
        prompt = self.supervisor._build_generation_prompt(
            problem_statement="Fix the bug.",
            generation=1,
            max_generations=1,
            turns_per_gen=10,
            lineage_context="",
        )
        self.assertIn("k.status()", prompt)
        self.assertIn("k.plugin(", prompt)
        # No plugin name is hardcoded here — the instruction is generic so any
        # future plugin (memoria, a new MCP router, ...) needs no prompt edit.
        self.assertNotIn("memoria", prompt.lower())

    def test_episode_mandate_mass_ratchet(self):
        # 2026-09-02 mandate reduction pass (evidence: docs/research/2026-09-02-concise-instructions-and-enforcement-evidence.md):
        # sentences that are now mechanically enforced elsewhere were pruned.
        # Cap: measured post-prune 1109 chars (~277 est tokens) + 10% headroom;
        # it only ever goes DOWN. Pre-prune was 1448 chars (~362 tokens).
        prompt = self.supervisor._build_generation_prompt(
            problem_statement="Fix the bug.",
            generation=1,
            max_generations=3,
            turns_per_gen=10,
            lineage_context="",
            workspace_root="/tmp/ws",
            verify_cmd="pytest -q",
            target_file="src/foo.py",
        )
        est_tokens = len(prompt) // 4
        self.assertLessEqual(est_tokens, 305,
                             f"episode mandate grew to ~{est_tokens} tokens; shrink the mandate, do not raise the cap")
        # Pruned: mechanically enforced by the bare-def interceptor
        # (driver.py) and by k.exec running with the episode cwd (kernel.py).
        self.assertNotIn("Never prefix", prompt)
        self.assertNotIn("creates NOTHING on disk", prompt)
        # Kept: judgment-critical or NOT mechanically enforced on the
        # supervisor path (the worker run_agent_loop call passes no
        # target_file/verify_cmd, so the ledger card and F4 auto-close are
        # inert here and the turn plan + ceiling sentence carry real weight).
        self.assertIn("k.status()", prompt)
        self.assertIn("Fix the bug.", prompt)
        self.assertIn("Turns 1-2", prompt)
        self.assertIn("ceiling, not a quota", prompt)


if __name__ == "__main__":
    unittest.main()


