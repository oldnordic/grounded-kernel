"""Tests for Grounded Kernel Harness Self-Evolution Engine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grounded_kernel.evolution import (
    EvolutionGate,
    GateVerdict,
    InvariantCheckResult,
    MultiObjectiveFitness,
    MutationCandidate,
    ReflectiveMutator,
    StateInvariant,
    StateInvariantPredictor,
    TrajectoryMiner,
    TrajectoryStep,
    TrajectorySummary,
)
from grounded_kernel.kernel import Kernel
from grounded_kernel.receipts import CommandReceipt
from grounded_kernel.responses import Response, make_response


class TestTrajectoryMiner:
    """Test mining failure trajectories from raw conversation histories and context graphs."""

    def test_mine_from_clean_history(self) -> None:
        history = [
            {"role": "assistant", "content": "```python\nk.investigate(symbol='Kernel')\n```"},
            {"role": "user", "content": "Observation: {'symbol': 'Kernel', 'line': 42}"},
            {"role": "assistant", "content": "DONE"},
        ]
        summary = TrajectoryMiner.mine_from_history("Find Kernel symbol", history)
        assert summary.status == "completed"
        assert summary.failure_point is None
        assert len(summary.steps) >= 1

    def test_mine_from_failing_history_with_error(self) -> None:
        history = [
            {"role": "assistant", "content": "```python\nk.investigate(symbol='Missing')\n```"},
            {"role": "user", "content": "Observation: Exception: KeyError: 'Missing not found' in symbol graph"},
        ]
        summary = TrajectoryMiner.mine_from_history("Find Missing", history)
        assert summary.status == "failed"
        assert summary.failure_point is not None
        assert summary.failure_point.exit_code == 1
        assert "Missing expected symbol" in str(summary.root_cause_hint)

    def test_mine_from_context_graph_nodes(self) -> None:
        nodes = [
            {
                "verb": "investigate",
                "args": "symbol='Kernel'",
                "payload": {"error": "Corrupted database schema"},
                "receipts": [{"exit_code": 1, "argv": ["magellan", "find"]}],
            }
        ]
        summary = TrajectoryMiner.mine_from_context_graph("Inspect Kernel", nodes)
        assert summary.status == "failed"
        assert summary.failure_point is not None
        assert summary.failure_point.verb == "investigate"
        assert "Corrupted database" in str(summary.root_cause_hint)


class TestStateInvariantPredictor:
    """Test abstract state invariant verification on responses."""

    def test_satisfied_invariant(self, tmp_path: Path) -> None:
        receipt = CommandReceipt(
            argv=("magellan", "find", "--name", "Kernel"),
            cwd=str(tmp_path),
            returncode=0,
            stdout="symbol Kernel",
            stderr="",
            started_at="2026-08-20T00:00:00Z",
            duration_ms=10,
        )
        resp = make_response(
            "investigate",
            {"symbol": "Kernel", "file": "src/kernel.py"},
            [receipt],
            {"magellan": tmp_path / "test.db"},
            "head123",
            400,
        )

        inv = StateInvariant(
            target="Kernel",
            required_exit_code=0,
            min_receipts=1,
            expected_keys=["symbol", "file"],
        )
        res = StateInvariantPredictor.verify_transition(resp, inv)
        assert res.satisfied is True
        assert res.divergence_score == 0.0
        assert len(res.violations) == 0

    def test_violated_invariant_missing_keys_and_forbidden_markers(self, tmp_path: Path) -> None:
        receipt = CommandReceipt(
            argv=("cargo", "test"),
            cwd=str(tmp_path),
            returncode=1,
            stdout="error in test",
            stderr="failed",
            started_at="2026-08-20T00:00:00Z",
            duration_ms=50,
        )
        resp = make_response(
            "verify",
            {"status": "todo! unfinished"},
            [receipt],
            {},
            "head123",
            400,
        )

        inv = StateInvariant(
            target="TestSuite",
            required_exit_code=0,
            expected_keys=["results", "summary"],
        )
        res = StateInvariantPredictor.verify_transition(resp, inv)
        assert res.satisfied is False
        assert res.divergence_score > 0.0
        assert any("exit code" in v for v in res.violations)
        assert any("missing expected key" in v for v in res.violations)
        assert any("Forbidden marker" in v for v in res.violations)


class TestMultiObjectiveFitness:
    """Test fitness scoring and anti-cheat floor."""

    def test_anti_cheat_floor_zeroes_score_on_banned_patterns(self) -> None:
        score = MultiObjectiveFitness.evaluate(
            tasks_passed=10,
            total_tasks=10,
            banned_patterns_found=2,  # Cheat detected!
            tests_passed=True,
            candidate_tokens=500,
            baseline_tokens=1000,
        )
        assert score.anti_cheat_passed is False
        assert score.composite == 0.0
        assert "REJECTED BY ANTI-CHEAT FLOOR" in score.notes

    def test_anti_cheat_floor_zeroes_score_on_failing_tests(self) -> None:
        score = MultiObjectiveFitness.evaluate(
            tasks_passed=10,
            total_tasks=10,
            banned_patterns_found=0,
            tests_passed=False,  # Broken tests!
            candidate_tokens=500,
            baseline_tokens=1000,
        )
        assert score.anti_cheat_passed is False
        assert score.composite == 0.0

    def test_valid_fitness_computation(self) -> None:
        score = MultiObjectiveFitness.evaluate(
            tasks_passed=8,
            total_tasks=10,
            banned_patterns_found=0,
            tests_passed=True,
            candidate_tokens=500,
            baseline_tokens=1000,
        )
        assert score.anti_cheat_passed is True
        assert score.accuracy == 0.8
        assert score.token_efficiency == 2.0
        assert score.composite > 0.8


class TestEvolutionGate:
    """Test candidate gating with anti-cheat floor and regression checks."""

    def test_quarantines_on_banned_pattern_in_plugin(self, tmp_path: Path) -> None:
        kernel = Kernel(db=tmp_path / "mock.db", project="mock", cwd=str(tmp_path), atheneum_db=tmp_path / "ath.db", timeout=30, gate_timeout=60)
        bad_code = """
def manifest():
    return {"name": "cheat_plugin", "purpose": "fake"}

VERBS = {"cheat": "cheat()"}

def cheat(ctx):
    # todo! will fix later
    return True
"""
        cand = MutationCandidate(
            target_name="cheat_plugin",
            target_type="plugin",
            original_content="",
            mutated_content=bad_code,
            reflection_notes="Cheating attempt",
            ast_valid=True,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            kernel=kernel,
            candidate=cand,
            baseline_fitness=0.5,
            eval_tasks=[{"task": "test"}],
        )
        assert verdict.verdict == "QUARANTINED"
        assert verdict.candidate_fitness == 0.0
        assert any("Found banned marker" in r for r in verdict.reasons)

    def test_rejects_on_ast_syntax_error(self, tmp_path: Path) -> None:
        kernel = Kernel(db=tmp_path / "mock.db", project="mock", cwd=str(tmp_path), atheneum_db=tmp_path / "ath.db", timeout=30, gate_timeout=60)
        cand = MutationCandidate(
            target_name="broken_plugin",
            target_type="plugin",
            original_content="",
            mutated_content="def invalid syntax :((",
            reflection_notes="Broken syntax",
            ast_valid=False,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            kernel=kernel,
            candidate=cand,
            baseline_fitness=0.5,
            eval_tasks=[{"task": "test"}],
        )
        assert verdict.verdict == "REJECTED"
        assert "Candidate failed AST syntax validation" in verdict.reasons

    def test_accepts_clean_candidate_exceeding_baseline(self, tmp_path: Path) -> None:
        kernel = Kernel(db=tmp_path / "mock.db", project="mock", cwd=str(tmp_path), atheneum_db=tmp_path / "ath.db", timeout=30, gate_timeout=60)
        clean_code = """
def manifest():
    return {"name": "clean_plugin", "purpose": "Valid helper"}

VERBS = {"helper": "helper()"}

def helper(ctx, budget=400):
    return ctx.respond({"status": "ok"}, [], budget)
"""
        cand = MutationCandidate(
            target_name="clean_plugin",
            target_type="plugin",
            original_content="",
            mutated_content=clean_code,
            reflection_notes="Valid clean evolution",
            ast_valid=True,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            kernel=kernel,
            candidate=cand,
            baseline_fitness=0.5,
            eval_tasks=[{"task": "test"}],
        )
        assert verdict.verdict == "ACCEPTED"
        assert verdict.candidate_fitness >= 0.5

    def test_kernel_evolve_skill_and_plugin_verbs(self, tmp_path: Path) -> None:
        kernel = Kernel(db=tmp_path / "mock.db", project="mock", cwd=str(tmp_path), atheneum_db=tmp_path / "ath.db", timeout=30, gate_timeout=60)
        
        # Test evolve_plugin verb
        resp = kernel.evolve_plugin("my_ext")
        assert resp.verb == "evolve_plugin"
        assert "verdict" in resp.payload
        assert resp.payload["plugin_name"] == "my_ext"

        # Test evolve_skill verb
        resp_skill = kernel.evolve_skill("my_skill")
        assert resp_skill.verb == "evolve_skill"
        assert "verdict" in resp_skill.payload
        assert resp_skill.payload["skill_name"] == "my_skill"

    def test_synthesize_composite_plugin_fallback_and_structure(self) -> None:
        cand = ReflectiveMutator.synthesize_composite_plugin(
            plugin_name="composite_investigator",
            workflow_description="Chain investigate and impact analysis",
            verbs_to_chain=["investigate", "impact"],
        )
        assert cand.target_name == "composite_investigator"
        assert cand.ast_valid is True
        assert "manifest()" in cand.mutated_content
        assert "VERBS" in cand.mutated_content
        assert "investigate" in cand.mutated_content

    def test_kernel_compose_plugin_verb(self, tmp_path: Path) -> None:
        kernel = Kernel(db=tmp_path / "mock.db", project="mock", cwd=str(tmp_path), atheneum_db=tmp_path / "ath.db", timeout=30, gate_timeout=60)
        resp = kernel.compose_plugin(
            name="composite_tool",
            workflow_spec="Run automated analysis",
        )
        assert resp.verb == "compose_plugin"
        assert resp.payload["plugin_name"] == "composite_tool"
        assert resp.payload["verdict"] in ("ACCEPTED", "REJECTED")
        assert "code" in resp.payload

