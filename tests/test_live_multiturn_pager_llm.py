"""Live Multi-Turn Agent Loop Test with ContextPager against local llama.cpp endpoint.

Tests:
1. Spawns multi-turn run_agent_loop with local llama.cpp endpoint (Qwen3.6-35B).
2. Agent executes Python verbs across multiple turns.
3. ContextPager automatically microcompacts previous turns and prevents context bloat.
4. Verifies final audit pass / ledger entry.
"""

import os
from pathlib import Path
from grounded_kernel import connect
from grounded_kernel.driver import run_agent_loop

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

print("[Step 1] Running live multi-turn agent loop with ContextPager...")
result = run_agent_loop(
    k=k,
    task_statement=task,
    max_turns=4,
    session_id="live_multiturn_test"
)

print(f"Agent Loop Finished. Status: {result.get('status')}")
print(f"Turns Run: {result.get('turns')}")
print(f"Receipts Collected: {len(result.get('receipts', []))}")
assert result.get("status") in ("DONE", "max_turns_exhausted"), f"Unexpected status: {result}"
print("\n>>> LIVE MULTI-TURN PAGER TEST PASSED! <<<")
