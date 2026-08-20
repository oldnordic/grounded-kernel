"""Live Multi-Turn Agent Loop Test with ContextPager against local llama.cpp endpoint."""

import os
import urllib.request
from pathlib import Path
import pytest
from grounded_kernel import connect
from grounded_kernel.driver import run_agent_loop


def _is_llama_running() -> bool:
    url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1") + "/models"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


@pytest.mark.skipif(not _is_llama_running(), reason="local llama.cpp server not running on :8080")
def test_live_multiturn_agent_loop_with_pager():
    os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:8080/v1"
    os.environ["GKH_LLM_API_KEY"] = "none"
    os.environ["GKH_LLM_MODEL"] = "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
    os.environ["GKH_LLM_MAX_TOKENS"] = "1024"

    k = connect("magellan", cwd="/home/feanor/Projects/magellan")

    task = (
        "Task: Check definition and impact of symbol run_watcher in Magellan.\n"
        "Step 1: Write a Python block calling k.investigate('run_watcher').\n"
        "Step 2: On next turn after receiving output, write DONE."
    )

    result = run_agent_loop(
        k=k,
        task_statement=task,
        max_turns=3,
        session_id="live_multiturn_test",
        guided=True,
    )

    assert result.get("status") in ("DONE", "UNKNOWN", "max_turns_exhausted"), f"Unexpected status: {result}"
