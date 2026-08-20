"""Live end-to-end test of ContextGraph + Thread Archival with local llama.cpp endpoint.

Tests:
1. Initialize Kernel with ContextGraph.
2. Open a thread and add symbol/decision nodes.
3. Compile tiered context and prompt the live LLM (Qwen3.6-35B) to solve a task.
4. Model emits Python code using kernel verbs.
5. Close thread and archive to SQLite disk store.
6. Verify active context collapses to 1-line summary.
7. Recall thread from SQLite archive and verify full provenance is restored.
"""

import os
import tempfile
from pathlib import Path
from grounded_kernel import connect

# Configure local llama.cpp endpoint
os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:8080/v1"
os.environ["GKH_LLM_API_KEY"] = "none"
os.environ["GKH_LLM_MODEL"] = "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
os.environ["GKH_LLM_MAX_TOKENS"] = "2048"

with tempfile.TemporaryDirectory() as tmpdir:
    archive_db = Path(tmpdir) / "live_archive.db"
    k = connect("magellan", cwd="/home/feanor/Projects/magellan")

    print("[Step 1] Initializing ContextGraph and Root Invariants...")
    k.context_graph.set_root_invariants([
        "Rule 1: Always verify with tests before claiming done",
        "Rule 2: Zero tolerance for stubs or fake returns"
    ])

    print("[Step 2] Opening Thread: thread-conv1d-fix...")
    k.open_thread(
        thread_id="thread-conv1d-fix",
        title="GDN Conv1D Cache Off-by-One Investigation",
        invariants=["SSM state cache must advance 1 step per token"]
    )

    k.context_graph.add_node(
        "node-sym-gdn",
        kind="symbol",
        label="GDN::step_conv1d",
        payload={"file": "src/cpu/gdn.rs", "line": 42, "defect": "Cache index was t instead of t+1"}
    )

    print("[Step 3] Compiling Tiered Context for LLM prompt...")
    comp_res = k.compile_context(max_tokens=2048)
    compiled_prompt = (
        f"{comp_res['compiled_context']}\n\n"
        "Task: Based on the active thread and symbol in Tier 1/2, write a Python code block calling "
        "k.investigate('run_watcher') to verify the call path."
    )

    print("[Step 4] Querying live local llama.cpp endpoint...")
    serve_res = k.serve(compiled_prompt)
    print(f"LLM Response Status: ok={serve_res['ok']}")
    print(f"LLM Completion Output (first 300 chars):\n{serve_res['content'][:300]}...\n")

    print("[Step 5] Closing thread and archiving to SQLite...")
    close_res = k.close_thread(
        thread_id="thread-conv1d-fix",
        summary="Investigated GDN cache indexing and verified with run_watcher",
        archive_db_path=str(archive_db)
    )
    print(f"Thread Archived. Summary Card: {close_res['summary_card']}")
    assert archive_db.exists(), "Archive DB must exist on disk"

    print("[Step 6] Compiling new context (Thread must appear collapsed as 1-line card)...")
    comp_collapsed = k.compile_context(max_tokens=2048)
    print("Collapsed Context Output:\n" + comp_collapsed['compiled_context'] + "\n")
    assert "GDN Conv1D Cache Off-by-One Investigation" in comp_collapsed['compiled_context']
    assert "[Thread:thread-conv1d-fix (ARCHIVED)]" in comp_collapsed['compiled_context']

    print("[Step 7] Demand-paging / Recalling thread from disk archive...")
    recall_res = k.recall_thread("thread-conv1d-fix", archive_db_path=str(archive_db))
    print(f"Recalled Thread: {recall_res['title']}, Nodes Restored: {recall_res['node_count']}")
    assert recall_res['node_count'] == 1
    assert recall_res['title'] == "GDN Conv1D Cache Off-by-One Investigation"

    print("\n>>> ALL LIVE LLAMA.CPP CONTEXT GRAPH TESTS PASSED! <<<")
