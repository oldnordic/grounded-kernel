"""Synthetic agentic-workload benchmark for OpenAI-compatible LLM servers.

Single-shot benchmarks miss what agentic traffic actually looks like: a
fixed system prompt + tool schema resent every round, history that grows
turn over turn, small user deltas. This measures two workloads instead:

  growing-history  -- system prompt + accumulating turns (agent loop)
  repeated-scaffold -- identical large prefix resent each round with a tiny
                        suffix change (prefix-cache / exact-skip relevant case)

Assumes one streamed SSE chunk with non-empty delta.content == one token,
matching llama.cpp/llama-rs server streaming behavior.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

SCAFFOLD = (
    "You have access to the following tools:\n"
    "- read_file(path: str) -> str: read a file's contents.\n"
    "- write_file(path: str, content: str) -> None: write a file.\n"
    "- run_shell(cmd: str) -> str: execute a shell command and return stdout.\n"
    "- search(query: str) -> list[str]: search the codebase for a symbol.\n"
    "Always respond with a single tool call in JSON form: "
    '{"tool": "<name>", "args": {...}}. Do not narrate outside the JSON.\n'
)


@dataclass
class RoundMetrics:
    round: int
    ttft_s: float
    decode_tok_s: float
    total_tokens: int
    latency_s: float
    text: str = ""


def compute_metrics(round_no, t_start, token_times):
    """Pure timing math, no I/O.

    token_times: monotonic timestamps, one per streamed content token, in
    arrival order. First timestamp marks time-to-first-token; tokens after
    the first make up the decode phase.
    """
    if not token_times:
        return RoundMetrics(round_no, ttft_s=0.0, decode_tok_s=0.0, total_tokens=0, latency_s=0.0)
    ttft = token_times[0] - t_start
    total = len(token_times)
    latency = token_times[-1] - t_start
    decode_tokens = total - 1
    decode_span = token_times[-1] - token_times[0]
    decode_tok_s = decode_tokens / decode_span if decode_tokens > 0 and decode_span > 0 else 0.0
    return RoundMetrics(round_no, ttft, decode_tok_s, total, latency)


def stream_round(round_no, lines, clock=time.monotonic):
    """Consume SSE `data: {...}` lines, return RoundMetrics with .text set.

    `lines` is any iterable of raw SSE line strings -- a live network stream
    or a canned list in tests -- so the timing math is testable without a
    server.
    """
    t_start = clock()
    token_times = []
    chunks = []
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            evt = json.loads(payload)
        except json.JSONDecodeError:
            continue
        choices = evt.get("choices") or [{}]
        delta = choices[0].get("delta", {})
        content = delta.get("content") or delta.get("reasoning_content") or ""
        if content:
            token_times.append(clock())
            chunks.append(content)
    metrics = compute_metrics(round_no, t_start, token_times)
    metrics.text = "".join(chunks)
    return metrics


def _fetch_lines(base_url, model, messages, max_tokens, timeout):
    url = base_url.rstrip("/") + "/v1/chat/completions"
    body = json.dumps(
        {"model": model, "messages": messages, "stream": True, "max_tokens": max_tokens}
    ).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for line in resp:
            decoded = line.decode("utf-8").strip()
            if decoded:
                yield decoded


def run_growing_history(base_url, model, rounds, system_prompt, max_tokens, timeout):
    messages = [{"role": "system", "content": system_prompt}]
    results = []
    for i in range(1, rounds + 1):
        messages.append(
            {"role": "user", "content": f"Tool result {i}: continue the task, step {i}."}
        )
        lines = _fetch_lines(base_url, model, messages, max_tokens, timeout)
        metrics = stream_round(i, lines)
        results.append(metrics)
        messages.append({"role": "assistant", "content": metrics.text or "(empty)"})
    return results


def run_repeated_scaffold(base_url, model, rounds, system_prompt, max_tokens, timeout):
    results = []
    for i in range(1, rounds + 1):
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": SCAFFOLD + f"\nrequest id: {i}"},
        ]
        lines = _fetch_lines(base_url, model, messages, max_tokens, timeout)
        metrics = stream_round(i, lines)
        results.append(metrics)
    return results


def print_table(title, results):
    print(f"\n=== {title} ===")
    header = f"{'round':>5}  {'ttft_ms':>9}  {'decode_tok/s':>13}  {'tokens':>7}  {'latency_ms':>11}"
    print(header)
    print("-" * len(header))
    for m in results:
        print(
            f"{m.round:>5}  {m.ttft_s * 1000:>9.1f}  {m.decode_tok_s:>13.1f}  "
            f"{m.total_tokens:>7}  {m.latency_s * 1000:>11.1f}"
        )
    if results:
        avg_ttft = sum(m.ttft_s for m in results) / len(results) * 1000
        avg_decode = sum(m.decode_tok_s for m in results) / len(results)
        print("-" * len(header))
        print(f"avg ttft_ms={avg_ttft:.1f}  avg decode_tok/s={avg_decode:.1f}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--model", default="default")
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--max-tokens", type=int, default=64)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--system", default="You are a coding agent working in a sandboxed repo."
    )
    args = parser.parse_args(argv)

    try:
        growing = run_growing_history(
            args.base_url, args.model, args.rounds, args.system, args.max_tokens, args.timeout
        )
        print_table("growing-history (agent loop, accumulating turns)", growing)

        scaffold = run_repeated_scaffold(
            args.base_url, args.model, args.rounds, args.system, args.max_tokens, args.timeout
        )
        print_table("repeated-scaffold (fixed prefix, tiny suffix delta)", scaffold)
    except urllib.error.URLError as exc:
        print(f"request to {args.base_url} failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
