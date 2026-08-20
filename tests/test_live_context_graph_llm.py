"""Live end-to-end test of ContextGraph + Thread Archival with local llama.cpp endpoint."""

import os
import tempfile
import urllib.request
from pathlib import Path
import pytest
from grounded_kernel import connect


def _is_llama_running() -> bool:
    url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1") + "/models"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


@pytest.mark.skipif(not _is_llama_running(), reason="local llama.cpp server not running on :8080")
def test_live_context_graph_and_thread_archival(tmp_path: Path):
    os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:8080/v1"
    os.environ["GKH_LLM_API_KEY"] = "none"
    os.environ["GKH_LLM_MODEL"] = "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
    os.environ["GKH_LLM_MAX_TOKENS"] = "2048"

    archive_db = tmp_path / "live_archive.db"
    k = connect("magellan", cwd="/home/feanor/Projects/magellan")

    # Step 1: Invariants
    k.context_graph.set_root_invariants([
        "Rule 1: Always verify with tests before claiming done",
        "Rule 2: Zero tolerance for stubs or fake returns"
    ])

    # Step 2: Open thread
    k.open_thread(
        thread_id="thread-conv1d-fix",
        title="GDN Conv1D Cache Off-by-One Investigation",
        invariants=["SSM state cache must advance 1 step per token"]
    )

    k.context_graph.add_node(
        node_id="node-sym-gdn",
        kind="symbol",
        label="GDN::step_conv1d",
        payload={"file": "src/cpu/gdn.rs", "line": 42, "defect": "Cache index was t instead of t+1"}
    )

    # Step 3: Compile context
    compiled = k.compile_context(max_tokens=2048)
    assert "[TIER 0: ROOT INVARIANTS]" in compiled["compiled_context"]
    assert "thread-conv1d-fix" in compiled["compiled_context"]

    # Step 4: Query LLM
    resp = k.serve(
        prompt="Analyze the active thread and verify if SSM state cache advances correctly.",
        system="You are a senior systems engineer operating GKH. Ground your claims in ContextGraph symbols."
    )
    assert resp.payload.get("ok") is True

    # Step 5: Close thread
    k.close_thread(
        thread_id="thread-conv1d-fix",
        summary="Investigated GDN cache indexing and verified with run_watcher",
        archive_db_path=str(archive_db)
    )

    # Step 6: Verify collapsed context
    collapsed = k.compile_context(max_tokens=2048)
    assert "[Thread:thread-conv1d-fix (ARCHIVED)]" in collapsed["compiled_context"]

    # Step 7: Recall thread from disk
    recalled = k.recall_thread(thread_id="thread-conv1d-fix", archive_db_path=str(archive_db))
    assert recalled.payload["thread_id"] == "thread-conv1d-fix"
    assert recalled.payload["title"] == "GDN Conv1D Cache Off-by-One Investigation"


