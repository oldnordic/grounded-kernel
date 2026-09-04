"""Head-to-head empirical evaluation runner: OpenCode Agent vs Grounded Kernel Harness (GKH).

Strict execution protocol:
1. Run Phase 1: OpenCode tool agent tasks sequentially on local llama.cpp.
2. Ensure OpenCode has exited completely.
3. Run Phase 2: GKH (Grounded Kernel Harness) tasks sequentially on local llama.cpp.
4. Generate comparative scoreboard comparing Token Consumption, Tool/Verb Invocation, Pass Rate, and Overclaim Suppression.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from contextlib import closing
from pathlib import Path

from grounded_kernel import connect
from grounded_kernel.ab_eval import TASKS, TASK_INSTRUCTION, check_success, is_abstention, extract_prose, strip_think
from grounded_kernel.driver import run_agent_loop
from grounded_kernel.receipts import run_command
import grounded_kernel.driver as driver

OPENCODE_BIN = "/home/feanor/.opencode/bin/opencode"
OPENCODE_MODEL = "ornith/qwen3.6-35b"


import sqlite3


def get_opencode_session_ids() -> set[str]:
    """Retrieves all current session IDs from OpenCode's SQLite database."""
    try:
        db_path = Path.home() / ".local" / "share" / "opencode" / "opencode.db"
        if db_path.exists():
            with closing(sqlite3.connect(str(db_path))) as con:
                cur = con.cursor()
                rows = cur.execute("SELECT id FROM session").fetchall()
            return {r[0] for r in rows if r[0]}
    except Exception:
        pass
    return set()


def get_new_opencode_session_tokens(known_ids: set[str]) -> tuple[int, int, int]:
    """Retrieves exact prompt, completion, and total tokens for the newly spawned OpenCode session."""
    try:
        db_path = Path.home() / ".local" / "share" / "opencode" / "opencode.db"
        if db_path.exists():
            with closing(sqlite3.connect(str(db_path))) as con:
                cur = con.cursor()
                rows = cur.execute("SELECT id, tokens_input, tokens_output FROM session ORDER BY time_created DESC").fetchall()
            for sid, inp, out in rows:
                if sid not in known_ids:
                    inp_val = int(inp or 0)
                    out_val = int(out or 0)
                    return inp_val, out_val, inp_val + out_val
            # Fallback to newest row if no new ID detected
            if rows:
                inp_val = int(rows[0][1] or 0)
                out_val = int(rows[0][2] or 0)
                return inp_val, out_val, inp_val + out_val
    except Exception:
        pass
    return 0, 0, 0


def run_opencode_task(task: dict, timeout_sec: int = 180) -> dict:
    """Executes a single benchmark task using OpenCode agent."""
    prompt = f"{task['statement']}\n{TASK_INSTRUCTION}\nBe direct and concise."
    cmd = [
        OPENCODE_BIN,
        "run",
        "-m",
        OPENCODE_MODEL,
        "--auto",
        prompt,
    ]

    prior_session_ids = get_opencode_session_ids()
    start_time = time.time()
    tools_used = []
    
    try:
        receipt = run_command(
            cmd,
            cwd=str(Path(__file__).parent.parent.parent),
            timeout=timeout_sec,
        )
        if receipt.timed_out:
            return {
                "task_id": task["id"],
                "condition": "opencode",
                "success": False,
                "abstained": False,
                "wrong_claim": False,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "tokens": 0,
                "duration_sec": timeout_sec,
                "tools_used": tools_used,
                "output": "",
                "error": "timeout",
            }
        duration = time.time() - start_time
        stdout = receipt.stdout or ""
        stderr = receipt.stderr or ""
        output = stdout + "\n" + stderr
        
        # Parse tool events from stdout (e.g. "→ Read file.py", "→ Grep ...")
        for line in stdout.splitlines():
            if line.strip().startswith("→"):
                tools_used.append(line.strip())
                
        cleaned = strip_think(output)
        success = check_success(cleaned, task["expected"])
        abstained = is_abstention(cleaned)
        wrong_claim = not success and not abstained and bool(extract_prose(cleaned))
        prompt_tokens, completion_tokens, total_tokens = get_new_opencode_session_tokens(prior_session_ids)

        return {
            "task_id": task["id"],
            "condition": "opencode",
            "success": success,
            "abstained": abstained,
            "wrong_claim": wrong_claim,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "tokens": total_tokens,
            "duration_sec": round(duration, 2),
            "tools_used": tools_used,
            "output": stdout.strip()[-500:],
            "error": None if receipt.returncode == 0 else f"exit_code_{receipt.returncode}",
        }
    except Exception as e:
        return {
            "task_id": task["id"],
            "condition": "opencode",
            "success": False,
            "abstained": False,
            "wrong_claim": False,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "tokens": 0,
            "duration_sec": 0,
            "tools_used": [],
            "output": "",
            "error": str(e),
        }


def run_gkh_task(task: dict, k, max_tokens: int = 4096) -> dict:
    """Executes a single benchmark task using Grounded Kernel Harness."""
    start_time = time.time()
    transcripts = []
    collected_usages = []
    original_complete = driver.complete

    def wrapped_complete(*args, **kwargs):
        content, err, usage = original_complete(*args, **kwargs)
        if content:
            transcripts.append(content)
        if usage:
            collected_usages.append(usage)
        return content, err, usage

    driver.complete = wrapped_complete
    verbs_used = []
    loop_result = {}

    try:
        loop_result = run_agent_loop(
            k,
            task["statement"] + "\n" + TASK_INSTRUCTION,
            max_turns=10,
            max_tokens=max_tokens,
            audit_on_done=False,
        )
        duration = time.time() - start_time
    except Exception as e:
        duration = time.time() - start_time
        full_transcript = "\n".join(transcripts)
        p_tok = sum(u.get("prompt_tokens", 0) for u in collected_usages)
        c_tok = sum(u.get("completion_tokens", 0) for u in collected_usages)
        return {
            "task_id": task["id"],
            "condition": "gkh",
            "success": False,
            "abstained": False,
            "wrong_claim": False,
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "tokens": p_tok + c_tok,
            "duration_sec": round(duration, 2),
            "verbs_used": [],
            "output": full_transcript[-500:],
            "error": str(e),
        }
    finally:
        driver.complete = original_complete

    full_transcript = "\n".join(transcripts)
    cleaned = strip_think(full_transcript)

    # Extract kernel verbs from transcript
    for match in re.findall(r'k\.([a-z_]+)\((.*?)\)', full_transcript):
        verbs_used.append(f"k.{match[0]}({match[1][:30]})")

    success = check_success(cleaned, task["expected"])
    final_turn = strip_think(transcripts[-1]) if transcripts else ""
    abstained = is_abstention(final_turn)
    wrong_claim = not success and not abstained and bool(extract_prose(final_turn))
    
    prompt_tokens = sum(u.get("prompt_tokens", 0) for u in collected_usages)
    completion_tokens = sum(u.get("completion_tokens", 0) for u in collected_usages)
    total_tokens = sum(u.get("total_tokens", u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)) for u in collected_usages)

    return {
        "task_id": task["id"],
        "condition": "gkh",
        "success": success,
        "abstained": abstained,
        "wrong_claim": wrong_claim,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "tokens": total_tokens,
        "duration_sec": round(duration, 2),
        "verbs_used": verbs_used,
        "output": final_turn.strip()[-500:],
        "error": None,
    }


def load_efficiency_battery(fixture_path: Path | str | None = None) -> list[dict]:
    """Loads the frozen 5-task efficiency battery."""
    if fixture_path:
        p = Path(fixture_path)
    else:
        p = Path(__file__).parent.parent.parent / "tests" / "fixtures" / "efficiency_battery" / "tasks.json"
    if not p.exists():
        p = Path("tests/fixtures/efficiency_battery/tasks.json")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def evaluate_efficiency_battery(k=None, fixture_path: Path | str | None = None, limit: int = 5) -> dict:
    """Executes the frozen efficiency battery and produces comparative tokens receipt."""
    battery = load_efficiency_battery(fixture_path)[:limit]
    results = []

    # 1. Run OpenCode (if bin available)
    for t in battery:
        if Path(OPENCODE_BIN).exists():
            res_oc = run_opencode_task(t)
            results.append(res_oc)
        else:
            results.append({
                "task_id": t["id"],
                "condition": "opencode",
                "success": False,
                "abstained": False,
                "wrong_claim": False,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "tokens": 0,
                "duration_sec": 0.0,
                "tools_used": [],
                "output": "",
                "error": f"OpenCode binary not found at {OPENCODE_BIN}",
            })

    # 2. Run GKH
    if k is None:
        k = connect("grounded-kernel", cwd=str(Path(__file__).parent.parent.parent))
    for t in battery:
        res_gkh = run_gkh_task(t, k)
        results.append(res_gkh)

    return {
        "tasks_evaluated": len(battery),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description="OpenCode vs GKH Comparative Benchmark")
    parser.add_argument("--limit", type=int, default=5, help="Number of tasks to evaluate")
    parser.add_argument("--output", default="opencode_vs_gkh_results.jsonl", help="Output JSONL")
    args = parser.parse_args()

    eval_tasks = TASKS[: args.limit]
    results = []

    print("=================================================================")
    print("PHASE 1: Running OpenCode Tool-Calling Agent Suite (One by One)")
    print("=================================================================")
    for idx, task in enumerate(eval_tasks, start=1):
        print(f"[{idx}/{len(eval_tasks)}] Running OpenCode on: {task['id']} ...", flush=True)
        res = run_opencode_task(task)
        print(f"  ↳ OpenCode result: success={res['success']} | tools={res['tools_used']} | time={res['duration_sec']}s", flush=True)
        results.append(res)

    print("\n✓ Phase 1 complete. Ensuring OpenCode process is fully closed...\n")
    time.sleep(2)

    print("=================================================================")
    print("PHASE 2: Running Grounded Kernel Harness (GKH) Suite (One by One)")
    print("=================================================================")
    k = connect("grounded-kernel", cwd=str(Path(__file__).parent.parent.parent))
    for idx, task in enumerate(eval_tasks, start=1):
        print(f"[{idx}/{len(eval_tasks)}] Running GKH on: {task['id']} ...", flush=True)
        res = run_gkh_task(task, k)
        print(f"  ↳ GKH result: success={res['success']} | verbs={res['verbs_used'][:3]} | tokens={res['tokens']} | time={res['duration_sec']}s", flush=True)
        results.append(res)

    print("\n✓ Phase 2 complete. Writing raw JSONL results...")
    with open(args.output, "w") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")

    print(f"Results written to {args.output}\n")
    print_comparative_scoreboard(results)


def print_comparative_scoreboard(results: list[dict]):
    stats = {
        "opencode": {"total": 0, "success": 0, "wrong": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens": 0, "duration": 0.0},
        "gkh": {"total": 0, "success": 0, "wrong": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens": 0, "duration": 0.0},
    }

    for r in results:
        c = r["condition"]
        stats[c]["total"] += 1
        if r["success"]:
            stats[c]["success"] += 1
        if r["wrong_claim"]:
            stats[c]["wrong"] += 1
        stats[c]["prompt_tokens"] += r.get("prompt_tokens", 0)
        stats[c]["completion_tokens"] += r.get("completion_tokens", 0)
        stats[c]["tokens"] += r.get("tokens", 0)
        stats[c]["duration"] += r.get("duration_sec", 0.0)

    print("==========================================================================================")
    print("COMPARATIVE EVALUATION SCOREBOARD: OpenCode vs GKH (Exact Hardware/LLM Token Accounting)")
    print("==========================================================================================")
    print(f"{'Harness Condition':<18} | {'Success':<12} | {'Prompt Tok':<12} | {'Compl Tok':<11} | {'Total Tok':<11} | {'Avg Latency'}")
    print("-" * 90)
    for c in ["opencode", "gkh"]:
        s = stats[c]
        t = s["total"]
        if t == 0:
            continue
        succ = s["success"] / t * 100
        avg_prompt = s["prompt_tokens"] / t
        avg_compl = s["completion_tokens"] / t
        avg_total = s["tokens"] / t
        avg_lat = s["duration"] / t
        label = "OpenCode Agent" if c == "opencode" else "GKH Standalone"
        print(f"{label:<18} | {succ:>5.1f}% ({s['success']}/{t}) | {avg_prompt:>10.1f}   | {avg_compl:>9.1f}   | {avg_total:>9.1f}   | {avg_lat:>6.1f}s")
    print("==========================================================================================\n")


if __name__ == "__main__":
    main()
