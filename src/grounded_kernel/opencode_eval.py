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
import subprocess
import sys
import time
from pathlib import Path

from grounded_kernel import connect
from grounded_kernel.ab_eval import TASKS, TASK_INSTRUCTION, check_success, is_abstention, extract_prose, strip_think
from grounded_kernel.driver import run_agent_loop
import grounded_kernel.driver as driver

OPENCODE_BIN = "/home/feanor/.opencode/bin/opencode"
OPENCODE_MODEL = "ornith/qwen3.6-35b"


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

    start_time = time.time()
    tools_used = []
    
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(Path(__file__).parent.parent.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_sec,
        )
        duration = time.time() - start_time
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        output = stdout + "\n" + stderr
        
        # Parse tool events from stdout (e.g. "→ Read file.py", "→ Grep ...")
        for line in stdout.splitlines():
            if line.strip().startswith("→"):
                tools_used.append(line.strip())
                
        cleaned = strip_think(output)
        success = check_success(cleaned, task["expected"])
        abstained = is_abstention(cleaned)
        wrong_claim = not success and not abstained and bool(extract_prose(cleaned))
        approx_tokens = len(output.split())

        return {
            "task_id": task["id"],
            "condition": "opencode",
            "success": success,
            "abstained": abstained,
            "wrong_claim": wrong_claim,
            "tokens": approx_tokens,
            "duration_sec": round(duration, 2),
            "tools_used": tools_used,
            "output": stdout.strip()[-500:],
            "error": None if proc.returncode == 0 else f"exit_code_{proc.returncode}",
        }
    except subprocess.TimeoutExpired:
        return {
            "task_id": task["id"],
            "condition": "opencode",
            "success": False,
            "abstained": False,
            "wrong_claim": False,
            "tokens": 0,
            "duration_sec": timeout_sec,
            "tools_used": tools_used,
            "output": "",
            "error": "timeout",
        }
    except Exception as e:
        return {
            "task_id": task["id"],
            "condition": "opencode",
            "success": False,
            "abstained": False,
            "wrong_claim": False,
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
    original_complete = driver.complete

    def wrapped_complete(*args, **kwargs):
        content, err, usage = original_complete(*args, **kwargs)
        if content:
            transcripts.append(content)
        return content, err, usage

    driver.complete = wrapped_complete
    verbs_used = []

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
        return {
            "task_id": task["id"],
            "condition": "gkh",
            "success": False,
            "abstained": False,
            "wrong_claim": False,
            "tokens": sum(len(t.split()) for t in transcripts),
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
    approx_tokens = sum(len(t.split()) for t in transcripts)

    return {
        "task_id": task["id"],
        "condition": "gkh",
        "success": success,
        "abstained": abstained,
        "wrong_claim": wrong_claim,
        "tokens": approx_tokens,
        "duration_sec": round(duration, 2),
        "verbs_used": verbs_used,
        "output": final_turn.strip()[-500:],
        "error": None,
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
        "opencode": {"total": 0, "success": 0, "wrong": 0, "tokens": 0, "duration": 0.0},
        "gkh": {"total": 0, "success": 0, "wrong": 0, "tokens": 0, "duration": 0.0},
    }

    for r in results:
        c = r["condition"]
        stats[c]["total"] += 1
        if r["success"]:
            stats[c]["success"] += 1
        if r["wrong_claim"]:
            stats[c]["wrong"] += 1
        stats[c]["tokens"] += r.get("tokens", 0)
        stats[c]["duration"] += r.get("duration_sec", 0.0)

    print("=================================================================")
    print("COMPARATIVE EVALUATION SCOREBOARD: OpenCode vs GKH")
    print("=================================================================")
    print(f"{'Harness Condition':<18} | {'Success Rate':<15} | {'Wrong Claim Rate':<17} | {'Avg Tokens':<12} | {'Avg Latency'}")
    print("-" * 80)
    for c in ["opencode", "gkh"]:
        s = stats[c]
        t = s["total"]
        if t == 0:
            continue
        succ = s["success"] / t * 100
        wrong = s["wrong"] / t * 100
        avg_tok = s["tokens"] / t
        avg_lat = s["duration"] / t
        print(f"{c:<18} | {succ:>6.1f}% ({s['success']:>2}/{t:<2}) | {wrong:>7.1f}% ({s['wrong']:>2}/{t:<2}) | {avg_tok:>10.1f} | {avg_lat:>6.1f}s")
    print("=================================================================\n")


if __name__ == "__main__":
    main()
