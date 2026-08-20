"""Live integration test for Self-Evolution engine against real local LLM (llama.cpp)."""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path

import pytest

from grounded_kernel.kernel import Kernel


# Configure local llama.cpp endpoint
os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:8080/v1"
os.environ["GKH_LLM_API_KEY"] = "none"
os.environ["GKH_LLM_MODEL"] = "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
os.environ["GKH_LLM_MAX_TOKENS"] = "2048"


def _is_llama_running() -> bool:
    url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1") + "/models"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


@pytest.mark.skipif(not _is_llama_running(), reason="local llama.cpp server not running on :8080")
class TestLiveEvolutionLLM:
    """Tests the self-evolution engine against a live local LLM."""

    def test_live_evolve_skill_recipe(self, tmp_path: Path) -> None:
        """Verify live Qwen3.6-35B reflectively mutates a skill recipe."""
        db_path = tmp_path / "test.db"
        ath_db = tmp_path / "ath.db"
        kernel = Kernel(
            db=db_path,
            project="test_proj",
            cwd=str(tmp_path),
            atheneum_db=ath_db,
            timeout=30,
            gate_timeout=60,
        )

        initial_recipe = [{"verb": "investigate", "args": {"symbol": "AgentLoop"}}]
        kernel.learn_skill("explore_agent", initial_recipe, receipts=[])

        resp = kernel.evolve_skill("explore_agent", eval_tasks=[{"task": "Explore agent structure"}])
        print("\n--- Live Evolve Skill Reflection ---")
        print(resp.payload.get("reflection"))
        print("--- Mutated Recipe ---")
        print(resp.payload.get("mutated_recipe"))

        assert resp.verb == "evolve_skill"
        assert resp.payload["skill_name"] == "explore_agent"
        assert "verdict" in resp.payload
        assert len(resp.payload["reflection"]) > 0

    def test_live_evolve_plugin_code(self, tmp_path: Path) -> None:
        """Verify live Qwen3.6-35B reflectively mutates Python plugin code."""
        db_path = tmp_path / "test.db"
        ath_db = tmp_path / "ath.db"
        kernel = Kernel(
            db=db_path,
            project="test_proj",
            cwd=str(tmp_path),
            atheneum_db=ath_db,
            timeout=30,
            gate_timeout=60,
        )

        initial_code = """
def manifest():
    return {"name": "metrics_helper", "purpose": "Compute symbol metrics"}

VERBS = {"get_metrics": "get_metrics(symbol)"}

def get_metrics(ctx, symbol: str, budget: int = 400):
    return ctx.respond({"metrics": {"loc": 10}}, [], budget)
"""

        resp = kernel.evolve_plugin("metrics_helper", code=initial_code, eval_tasks=[{"task": "Get metrics"}])
        print("\n--- Live Evolve Plugin Reflection ---")
        print(resp.payload.get("reflection"))
        print("--- Mutated Code ---")
        print(resp.payload.get("mutated_code"))

        assert resp.verb == "evolve_plugin"
        assert resp.payload["plugin_name"] == "metrics_helper"
        assert "verdict" in resp.payload
        assert len(resp.payload["reflection"]) > 0
