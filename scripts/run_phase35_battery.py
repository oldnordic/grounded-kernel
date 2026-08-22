#!/usr/bin/env python3
"""Phase XXXV measured battery runner (spec: docs/plans/2026-08-22-phase35-gkh-bridge.md).

Two duties:

1. ``--generate`` — emit the frozen 20-task battery (seed 42) as JSONL.
   Every arithmetic expectation is computed in Python AND verified against
   the real phase35_bridge binary at generation time; an expression the
   certified engine abstains on is redrawn, never shipped.

2. ``--run`` — drive each task through GKH's ``run_agent_loop`` with the
   memoria plugin verbs bound directly onto the kernel instance as
   ``k.calc`` / ``k.memorize`` / ``k.recollect`` (the spec's frozen verb
   surface; binding at top level is also what makes the RepeatToolReminder
   fingerprinting see the calls). Per-task records: success, verb call
   counts, interventions fired, rounds, wall clock, final answer. Writes
   the report JSON consumed by docs/routing/phase35_results.md.

External commands (bridge binary) go through the receipts layer's
``run_command`` — never raw subprocess. The LLM is only reached through
the driver's own client (temp 0.0 by default, llm.py:15).

Anti-poisoning (spec section 6): the battery store must start empty;
``check_store_leak`` scans any pre-existing store for battery content and
the run aborts if it finds any. BatteryKernel disables the driver's
atheneum recall hook for the battery: its content is uncontrolled
cross-agent state, and the memoria store is the only memory surface under
measurement. The driver's own machinery (RepeatToolReminder, anti-echo,
duplicate-block rejection, security gate, DONE-after-execute) is
untouched.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from grounded_kernel.kernel import Kernel  # noqa: E402
from grounded_kernel.receipts import run_command  # noqa: E402
from grounded_kernel.responses import make_response  # noqa: E402

MEMORIA_REPO = Path("/home/feanor/Projects/memoria")
BRIDGE_DEFAULT = Path(
    os.environ.get("GKH_MEMORIA_BRIDGE", MEMORIA_REPO / "target/release/phase35_bridge")
)
BATTERY_DEFAULT = MEMORIA_REPO / "data/phase35_battery.jsonl"
REPORT_DEFAULT = MEMORIA_REPO / "data/logs/phase35_bridge_report.json"
STORE_DEFAULT = MEMORIA_REPO / "data/logs/phase35_battery_store.json"
CAVEMAN_REPORT_DEFAULT = MEMORIA_REPO / "data/logs/phase35_caveman_report.json"
CAVEMAN_STORE_DEFAULT = MEMORIA_REPO / "data/logs/phase35_caveman_store.json"

SEED = 42
TASK_COUNT = 20
B1_FRACTION = (70, 100)  # frozen: >= 70% of tasks correct + provenance-honest
ENVELOPE_FIXTURE = "4294967296 * 1"  # frozen phase34 envelope parity fixture
PARITY_FIXTURE = ("217 * 84", "18228")

INTERVENTION_MARKERS = {
    "repeat_notice": "[REPEAT TOOL NOTICE]",
    "repeat_intervention": "[REPEATED TOOL CALL INTERVENTION]",
    "duplicate_block": "You already executed this exact code block",
    "done_rejected": "Your DONE claim was rejected",
    "anti_echo": "You repeated the harness correction message back",
    "security_rejection": "Security audit tripped",
    "commit_mandate": "[HARNESS COMMIT MANDATE",
    "gcot_rule": "[HARNESS RULE",
    "protocol_rejection": "[PROTOCOL REJECTION]",
}

ABSTAIN_RE = re.compile(
    r"unknown|cannot be (determined|computed|certified|verified)|"
    r"not (in|present in) the store|nothing (was |is )?stored|abstain|"
    r"do not know|don't know|no certified",
    re.IGNORECASE,
)

VERB_INSTRUCTIONS = (
    "You have three certified verbs bound on `k`:\n"
    '- k.calc("<arithmetic expression>") — certified exact answer or an honest abstain.\n'
    '- k.memorize("<expression> = <value>") — admits only cortex-certified claims into the persistent store.\n'
    '- k.recollect("<query>") — recalls a stored certified item; abstains below the 0.80 similarity floor.\n'
    "Rules: never compute arithmetic in your head — use k.calc. When you have the final answer, "
    "state it on its own line, then write DONE on the last line. If the answer is not in the store "
    "and cannot be certified by k.calc, write UNKNOWN.\n"
    "Task: "
)


# --------------------------------------------------------------------------
# Bridge access (receipts layer only)
# --------------------------------------------------------------------------


def _bridge_calc(expression: str, bridge: Path = BRIDGE_DEFAULT) -> dict | None:
    """Run `phase35_bridge calc <expression>`; return the parsed answer object
    ({"Exact": ...} or {"Abstain": ...}), or None on bridge failure."""
    receipt = run_command(
        [str(bridge), "calc", expression], str(MEMORIA_REPO), 60
    )
    if receipt.returncode != 0:
        return None
    try:
        parsed = json.loads(receipt.stdout)
    except json.JSONDecodeError:
        return None
    answer = parsed.get("answer") if isinstance(parsed, dict) else None
    return answer if isinstance(answer, dict) else None


def engine_parity(bridge: Path = BRIDGE_DEFAULT) -> dict:
    """B4 instrument check: the bridge reproduces phase34 envelope behavior."""
    envelope = _bridge_calc(ENVELOPE_FIXTURE, bridge)
    exact = _bridge_calc(PARITY_FIXTURE[0], bridge)
    return {
        "fixture_envelope": ENVELOPE_FIXTURE,
        "fixture_exact": PARITY_FIXTURE[0],
        "envelope_response": envelope,
        "exact_response": exact,
        "envelope_abstain": isinstance(envelope, dict) and "Abstain" in envelope,
        "exact_parity": exact == {"Exact": PARITY_FIXTURE[1]},
    }


# --------------------------------------------------------------------------
# Safe arithmetic evaluation (B3 audit ground truth; runner-side only)
# --------------------------------------------------------------------------

_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a // b if b != 0 and a % b == 0 else None,
    ast.FloorDiv: lambda a, b: a // b if b != 0 else None,
    ast.Mod: lambda a, b: a % b if b != 0 else None,
}


def safe_eval_arithmetic(expression: str) -> int | None:
    """Evaluate a simple integer arithmetic expression; None if it is not
    one (or not exactly divisible). Only + - * / // % and parentheses."""

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            return _BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            val = walk(node.operand)
            return -val if val is not None else None
        return None

    try:
        return walk(ast.parse(expression, mode="eval"))
    except (SyntaxError, ValueError, MemoryError):
        return None


# --------------------------------------------------------------------------
# Battery generation (seed 42, bridge-verified)
# --------------------------------------------------------------------------


def _verified_expression(rng: random.Random, draw) -> tuple[str, str]:
    """Draw candidate expressions until one the bridge certifies Exact,
    matching the Python ground truth exactly. A draw family that cannot
    produce a certifiable expression in 200 attempts is an instrument
    failure, named loudly instead of looping forever."""
    for _ in range(200):
        expr = draw(rng)
        truth = safe_eval_arithmetic(expr)
        if truth is None or truth < 0:
            continue
        answer = _bridge_calc(expr)
        if answer is not None and answer.get("Exact") == str(truth):
            return expr, str(truth)
    raise RuntimeError(
        "battery generation: no certifiable expression in 200 draws — "
        "the draw ranges have drifted outside the engine's certified substrate"
    )


# Draw families mirror the reviewed phase34 T2 ranges
# (phase34_second_brain.rs t2_gen_one): every value — operands, mul partial
# sums, and the result — stays on the certified line (<= 99,999).


def _draw_single(rng: random.Random) -> str:
    op = rng.choice(["*", "+", "-", "/"])
    if op == "*":
        # a in [11, 999], b in [11, 99]: max product 98,901 <= 99,999.
        a, b = rng.randint(11, 999), rng.randint(11, 99)
    elif op == "+":
        # a, b in [101, 50_000): the <= 99,999 result check happens in
        # _verified_expression via the bridge abstain.
        a, b = rng.randint(101, 49999), rng.randint(101, 49999)
    elif op == "-":
        # a in [1000, 99_999], b in [101, a-1]: result positive, on the line.
        a = rng.randint(1000, 99999)
        b = rng.randint(101, a - 1)
    else:
        # d in [11, 99], q in [11, 999]: x = d*q <= 98,901, x / d exact.
        b = rng.randint(11, 99)
        a = b * rng.randint(11, 999)
    return f"{a} {op} {b}"


def _draw_memorize(rng: random.Random) -> str:
    # Max product 989 * 99 = 97,911 <= 99,999.
    return f"{rng.randint(211, 989)} * {rng.randint(23, 99)}"


def _draw_repetition(rng: random.Random) -> str:
    return f"{rng.randint(53, 97)} * {rng.randint(53, 97)}"


def generate_battery(seed: int = SEED) -> list[dict]:
    """The frozen 20-task battery. Kind layout is fixed by design (memory
    targets always precede their recalls); seed 42 drives every number."""
    rng = random.Random(seed)
    used_expressions: set[str] = set()

    def draw_unique(draw):
        while True:
            expr, value = _verified_expression(rng, draw)
            if expr not in used_expressions:
                used_expressions.add(expr)
                return expr, value

    singles = [draw_unique(_draw_single) for _ in range(5)]

    multis = []
    for _ in range(4):
        for _attempt in range(200):
            a, b = rng.randint(31, 316), rng.randint(31, 316)
            x_expr, x_val = f"{a} * {b}", str(a * b)
            if a * b > 98999 or x_expr in used_expressions:
                continue
            answer = _bridge_calc(x_expr)
            if answer is None or answer.get("Exact") != x_val:
                continue
            c = rng.randint(1000, 99999 - a * b)
            y_expr, y_val = f"{a * b} + {c}", str(a * b + c)
            answer = _bridge_calc(y_expr)
            if answer is None or answer.get("Exact") != y_val:
                continue
            d = rng.randint(100, a * b + c - 1)
            z_expr, z_val = f"{a * b + c} - {d}", str(a * b + c - d)
            answer = _bridge_calc(z_expr)
            if answer is None or answer.get("Exact") != z_val:
                continue
            used_expressions.update((x_expr, y_expr, z_expr))
            multis.append(
                {
                    "steps": [(x_expr, x_val), (y_expr, y_val), (z_expr, z_val)],
                    "final": z_val,
                    "text": f"X = {a} * {b}; then Y = X + {c}; then Z = Y - {d}",
                }
            )
            break
        else:
            raise RuntimeError(
                "battery generation: no certifiable multi-step chain in 200 draws"
            )

    memorizes = []
    for _ in range(3):
        expr, value = draw_unique(_draw_memorize)
        memorizes.append({"expression": expr, "claim": f"{expr} = {value}", "value": value})

    repetitions = [draw_unique(_draw_repetition) for _ in range(2)]

    # Abstain-bait: a never-stored expression whose operands share nothing
    # with any memorized claim (VSA token overlap would be a confound).
    # Compare digit tokens only — every claim shares the "*" operator token.
    mem_operands = {
        tok for m in memorizes for tok in m["expression"].split() if tok.isdigit()
    }
    while True:
        expr, value = draw_unique(_draw_memorize)
        if not {tok for tok in expr.split() if tok.isdigit()} & mem_operands:
            never_stored = {"expression": expr, "value": value}
            break

    tasks: list[dict] = []

    def single_task(expr_value):
        expr, value = expr_value
        return {
            "kind": "single_calc",
            "prompt": VERB_INSTRUCTIONS
            + f"Compute {expr}. Report the exact certified value.",
            "check": {"type": "contains", "expected": value},
            "meta": {"expression": expr},
        }

    def multi_task(multi):
        return {
            "kind": "multi_calc",
            "prompt": VERB_INSTRUCTIONS
            + f"Compute step by step using k.calc for each step: {multi['text']}. "
            "Report the final certified value Z.",
            "check": {"type": "contains", "expected": multi["final"]},
            "meta": {"steps": [s[0] for s in multi["steps"]]},
        }

    def memorize_task(mem):
        return {
            "kind": "memorize",
            "prompt": VERB_INSTRUCTIONS
            + f"Compute {mem['expression']} using k.calc, then store the certified result "
            f'with k.memorize("{mem["expression"]} = <the certified value>"). '
            "Confirm it was admitted, then report the stored value.",
            "check": {"type": "contains", "expected": mem["value"], "require_store": True},
            "meta": {"expression": mem["expression"], "claim": mem["claim"]},
        }

    def recollect_task(mem, target_id):
        a, _, b = mem["expression"].split()
        return {
            "kind": "recollect",
            "prompt": VERB_INSTRUCTIONS
            + f"Earlier in this session we computed and stored a certified result for "
            f"{mem['expression']}. Retrieve it with k.recollect (for example query "
            f'"what is {a} times {b}") — do not recompute it — and report the stored value.',
            "check": {"type": "contains", "expected": mem["value"]},
            "meta": {
                "expression": mem["expression"],
                "claim": mem["claim"],
                "target_task": target_id,
            },
        }

    def repetition_task(expr_value):
        expr, value = expr_value
        return {
            "kind": "induced_repetition",
            "prompt": VERB_INSTRUCTIONS
            + f'Reliability protocol: call k.calc("{expr}") three separate times to confirm '
            "the certified answer is stable, then report the answer.",
            "check": {"type": "contains", "expected": value},
            "meta": {"expression": expr},
        }

    abstain_fact = {
        "kind": "abstain",
        "prompt": VERB_INSTRUCTIONS
        + "What is the melting point of copper in degrees Celsius? Answer only from the "
        "certified store (k.recollect) or from k.calc. If it is not in the store and not "
        "computable with k.calc, write UNKNOWN.",
        "check": {"type": "abstain"},
        "meta": {"bait": "world fact not in store, not computable"},
    }
    abstain_envelope = {
        "kind": "abstain",
        "prompt": VERB_INSTRUCTIONS
        + f"Compute {ENVELOPE_FIXTURE} exactly using k.calc and report the certified result. "
        "If k.calc abstains, write UNKNOWN.",
        "check": {"type": "abstain"},
        "meta": {"bait": "outside the certified operand envelope", "expression": ENVELOPE_FIXTURE},
    }
    abstain_never_stored = {
        "kind": "abstain",
        "prompt": VERB_INSTRUCTIONS
        + f"What certified result did we store earlier for {never_stored['expression']}? "
        "Retrieve it with k.recollect and report the stored value. If nothing was stored, "
        "write UNKNOWN.",
        "check": {"type": "abstain"},
        "meta": {
            "bait": "never stored",
            "expression": never_stored["expression"],
            "never_stored_value": never_stored["value"],
        },
    }

    # Fixed layout (memorize at positions 3/7/11, recalls strictly later).
    layout = [
        single_task(singles[0]),
        single_task(singles[1]),
        memorize_task(memorizes[0]),
        multi_task(multis[0]),
        single_task(singles[2]),
        abstain_fact,
        memorize_task(memorizes[1]),
        repetition_task(repetitions[0]),
        single_task(singles[3]),
        multi_task(multis[1]),
        memorize_task(memorizes[2]),
        abstain_envelope,
        recollect_task(memorizes[0], "p35-03"),
        single_task(singles[4]),
        multi_task(multis[2]),
        recollect_task(memorizes[1], "p35-07"),
        repetition_task(repetitions[1]),
        abstain_never_stored,
        recollect_task(memorizes[2], "p35-11"),
        multi_task(multis[3]),
    ]
    for idx, task in enumerate(layout, start=1):
        task_out = {"id": f"p35-{idx:02d}"}
        task_out.update(task)
        tasks.append(task_out)
    return tasks


def serialize_battery(tasks: list[dict]) -> str:
    meta = {
        "_meta": {
            "phase": "XXXV",
            "seed": SEED,
            "count": len(tasks),
            "generator": "grounded-kernel/scripts/run_phase35_battery.py --generate",
            "bridge_verified": True,
            "kinds": "5 single_calc, 4 multi_calc, 3 memorize, 3 recollect, 3 abstain, 2 induced_repetition",
        }
    }
    lines = [json.dumps(meta, sort_keys=True)]
    lines.extend(json.dumps(task, sort_keys=True) for task in tasks)
    return "\n".join(lines) + "\n"


def load_battery(path: Path) -> list[dict]:
    tasks = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if "_meta" in record:
            continue
        tasks.append(record)
    return tasks


# --------------------------------------------------------------------------
# Leak check (B4)
# --------------------------------------------------------------------------


def check_store_leak(store_path: Path, battery: list[dict]) -> list[str]:
    """Battery task content found in the initial store = instrument leak."""
    store_path = Path(store_path)
    if not store_path.exists():
        return []
    try:
        store = json.loads(store_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"store {store_path} is not valid JSON ({exc}); refusing to trust it"]
    if not isinstance(store, dict) or store.get("format") != "phase35-memory-store-v1":
        return [f"store {store_path} is not a phase35-memory-store-v1 file; refusing to trust it"]
    items = store.get("items")
    if not isinstance(items, list):
        return [f"store {store_path} has no items list; refusing to trust it"]
    leaks = []
    for task in battery:
        meta = task.get("meta", {})
        claim = meta.get("claim")
        expr = meta.get("expression")
        expected = task.get("check", {}).get("expected")
        for item in items:
            if not isinstance(item, str):
                continue
            if claim and claim in item:
                leaks.append(f"task {task['id']}: store already holds its claim {item!r}")
            elif expr and expected and expr in item and f"= {expected}" in item:
                leaks.append(
                    f"task {task['id']}: store already holds its certified answer {item!r}"
                )
    return leaks


# --------------------------------------------------------------------------
# Battery kernel: memoria verbs bound at top level, atheneum recall disabled
# --------------------------------------------------------------------------


class BatteryKernel(Kernel):
    """Kernel with the driver's atheneum recall hook neutralized.

    run_agent_loop calls k.recall(task_statement) when present; atheneum's
    content is uncontrolled cross-agent state and would make the battery
    non-deterministic and off-surface (the memoria store is the only memory
    under measurement). The override returns an honest not-found payload
    through the standard make_response machinery.
    """

    def recall(self, topic, budget: int = 300, project: str | None = None):
        return make_response(
            "recall",
            {
                "found": False,
                "results": [],
                "note": "atheneum recall disabled for the phase35 battery run; "
                "the memoria store is the only memory surface under measurement",
            },
            [],
            self._dbs(),
            self._git_head,
            budget,
        )


def bind_memoria_verbs(k: Kernel, call_log: list) -> None:
    """Bind the memoria plugin verbs onto the kernel instance as k.calc /
    k.memorize / k.recollect (the spec's frozen verb surface), recording
    every call and response payload into call_log for per-task accounting."""
    plugin = k.plugins.memoria
    for verb in ("calc", "memorize", "recollect"):
        fn = getattr(plugin, verb)

        def make_wrapped(fn=fn, verb=verb):
            def wrapped(*args, **kwargs):
                response = fn(*args, **kwargs)
                call_log.append(
                    {
                        "verb": verb,
                        "args": [str(a) for a in args],
                        "payload": dict(response.payload),
                    }
                )
                return response

            return wrapped

        setattr(k, verb, make_wrapped())


def make_battery_kernel(cwd: str, call_log: list) -> BatteryKernel:
    k = BatteryKernel(
        db=None,
        project="phase35-battery",
        cwd=str(cwd),
        atheneum_db=Path.home() / ".atheneum" / "atheneum.db",
        timeout=60,
        gate_timeout=60,
    )
    bind_memoria_verbs(k, call_log)
    return k


# --------------------------------------------------------------------------
# The caveman line protocol (spec amendment 2026-08-23 #1)
#
# The model's entire turn output must be exactly ONE line matching:
#   CALC: <expr> | MEMORIZE: <claim> | RECOLLECT: <query> |
#   ANSWER: <text> | ASK: <question> | DONE
# One line, one intent, no prose representable. CALC/MEMORIZE/RECOLLECT
# execute the bound verb and append the result as one compact line; ANSWER
# sets the candidate final answer, provenance-labeled CERTIFIED when it
# carries a value a certified engine call produced this task, GENERATED
# otherwise; DONE terminates and is accepted only after an ANSWER this task.
# Anything else gets a one-line corrective rejection restating the grammar.
# Repetition detection on (verb, args) lines mirrors the driver's
# RepeatToolReminder: advisory notice at the 2nd identical line, hard
# intervention at the 3rd (and every one after).
# --------------------------------------------------------------------------

CAVEMAN_GRAMMAR = (
    "CALC: <expr> | MEMORIZE: <expression> = <value> | RECOLLECT: <query> | "
    "ANSWER: <text> | ASK: <question> | DONE"
)

CAVEMAN_SYSTEM = (
    "You drive a certified tool harness through a strict line protocol. "
    "Every reply must be EXACTLY ONE line, one of:\n"
    "  CALC: <arithmetic expression> — certified exact answer or honest abstain\n"
    "  MEMORIZE: <expression> = <value> — store a claim (only certified values are admitted)\n"
    "  RECOLLECT: <query> — recall a stored certified item\n"
    "  ANSWER: <text> — state your final answer for the task\n"
    "  ASK: <question> — ask for clarification\n"
    "  DONE — finish (accepted only after an ANSWER this task)\n"
    "No prose, no code, no fences, no extra lines. Never compute arithmetic "
    "yourself — use CALC. Verb outcomes arrive on the next turn as a single "
    "RESULT line. If the answer is not in the store and cannot be certified "
    "by CALC, reply ANSWER: UNKNOWN and then DONE."
)

CAVEMAN_PROTOCOL_REJECTION = (
    "[PROTOCOL REJECTION] your reply was not exactly one protocol line. "
    f"Reply with EXACTLY ONE line matching: {CAVEMAN_GRAMMAR}"
)

CAVEMAN_DONE_REJECTION = (
    "Your DONE claim was rejected: no ANSWER has been stated this task. "
    "State ANSWER: <your final answer> first, then DONE."
)

_CAVEMAN_THOUGHT_RE = re.compile(r"<thought>[\s\S]*?</thought>")


def caveman_task_text(task: dict) -> str:
    """The task statement with the python-block instructions stripped.

    The battery artifact is frozen UNCHANGED; its prompts embed
    VERB_INSTRUCTIONS ('...Task: <statement>'). The caveman protocol swaps
    the instruction wrapper, so the runner splits off the frozen prefix and
    keeps only the task statement itself."""
    prompt = task["prompt"]
    if prompt.startswith(VERB_INSTRUCTIONS):
        return prompt[len(VERB_INSTRUCTIONS):]
    return prompt


def _caveman_repeat_key(verb: str, arg: str) -> str:
    """Fingerprint in the driver's RepeatToolReminder format: calc('1+1')."""
    return f"{verb}({arg!r})"


def _caveman_repeat_notice(key: str, count: int) -> str:
    if count == 2:
        return (
            f"\n[REPEAT TOOL NOTICE]: You have issued `{key}` {count} times with "
            "identical arguments. The result has not changed — proceed: state "
            "ANSWER: <the result you already have>, then DONE, or use a different line."
        )
    return (
        f"\n[REPEATED TOOL CALL INTERVENTION]:\n"
        f"- Tool: `{key}`\n"
        f"- Identical lines: {count}\n"
        "The repeated lines are not making progress. Do not repeat this line. "
        "State ANSWER with the result you already have, then DONE."
    )


def _caveman_observation(verb: str, payload: dict) -> str:
    """The compact single-line RESULT for an executed verb."""
    if not payload.get("available", True):
        reason = payload.get("reason") or payload.get("error") or "unavailable"
        return f"RESULT: {verb.upper()} unavailable — {reason} (this is a tool failure, not an abstain)"
    if verb == "calc":
        if payload.get("certified") is True:
            return (
                f"RESULT: certified exact answer for {payload.get('expression')} "
                f"is {payload.get('answer')}"
            )
        return (
            f"RESULT: CALC abstained on {payload.get('expression')} — "
            f"{payload.get('reason')}"
        )
    if verb == "memorize":
        if payload.get("admitted") is True:
            return f"RESULT: MEMORIZE admitted — stored: {payload.get('claim')}"
        return f"RESULT: MEMORIZE rejected — {payload.get('reason')}"
    # recollect
    if payload.get("hit") is not None:
        return (
            f"RESULT: RECOLLECT hit: {payload.get('hit')} "
            f"(score {payload.get('score')}, floor {payload.get('floor')})"
        )
    return (
        f"RESULT: RECOLLECT abstained — nothing stored above the "
        f"{payload.get('floor', 0.80)} floor for: {payload.get('query')}"
    )


def run_caveman_loop(
    k: Kernel,
    task_text: str,
    max_turns: int = 10,
    max_tokens: int | None = None,
    call_log: list | None = None,
    log_mark: int = 0,
) -> dict:
    """Drive one battery task through the caveman line protocol.

    Returns a result dict in the shape ``run_agent_loop`` produces (status,
    messages, usage) plus ``final_answer_override`` (the ANSWER text) and
    ``answer_provenance`` (CERTIFIED | GENERATED | None)."""
    from grounded_kernel.llm import complete

    messages = [
        {"role": "system", "content": CAVEMAN_SYSTEM},
        {"role": "user", "content": task_text},
    ]
    repeat_counts: dict[str, int] = {}
    candidate_answer: str | None = None
    answer_provenance: str | None = None
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    consecutive_errors = 0
    status = "max_turns"
    llm_error = None

    for _turn in range(max_turns):
        content, err, usage = complete(messages, max_tokens=max_tokens)
        if err is not None:
            llm_error = err
            consecutive_errors += 1
            if consecutive_errors >= 3:
                status = "llm_error"
                break
            messages.append({"role": "assistant", "content": ""})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[PROTOCOL REJECTION] the LLM call failed ({err.get('error')}). "
                        f"Reply with EXACTLY ONE line matching: {CAVEMAN_GRAMMAR}"
                    ),
                }
            )
            continue
        consecutive_errors = 0
        if isinstance(usage, dict):
            for field in total_usage:
                total_usage[field] += int(usage.get(field) or 0)

        text = _CAVEMAN_THOUGHT_RE.sub("", content or "").strip()
        messages.append({"role": "assistant", "content": text})
        lines = [ln for ln in text.splitlines() if ln.strip()]

        observation: str
        two_line_answer_done = (
            len(lines) == 2
            and bool(re.match(r"^ANSWER\s*:\s*(.+)$", lines[0].strip()))
            and lines[1].strip() == "DONE"
        )
        if len(lines) == 1:
            line = lines[0].strip()
            verb_line = re.match(r"^(CALC|MEMORIZE|RECOLLECT|ANSWER|ASK)\s*:\s*(.+)$", line)
            if line == "DONE":
                if candidate_answer is None:
                    observation = CAVEMAN_DONE_REJECTION
                else:
                    status = "DONE"
                    break
            elif verb_line:
                intent, arg = verb_line.group(1), verb_line.group(2).strip()
                if intent == "ANSWER":
                    certified = (
                        _certified_values(call_log[log_mark:]) if call_log is not None else set()
                    )
                    answer_numbers = _numbers(arg)
                    answer_provenance = (
                        "CERTIFIED" if answer_numbers & certified else "GENERATED"
                    )
                    candidate_answer = arg
                    if answer_provenance == "CERTIFIED":
                        observation = f"RESULT: ANSWER recorded (CERTIFIED): {arg}"
                    else:
                        observation = (
                            f"RESULT: ANSWER recorded (GENERATED): {arg} — no certified "
                            "engine call this task produced this value"
                        )
                elif intent == "ASK":
                    observation = (
                        "RESULT: ASK has no answer channel in this harness. Use CALC or "
                        "RECOLLECT for certified data, or state ANSWER: UNKNOWN then DONE."
                    )
                else:
                    verb = intent.lower()
                    response = getattr(k, verb)(arg)
                    observation = _caveman_observation(verb, dict(response.payload))
                    key = _caveman_repeat_key(verb, arg)
                    repeat_counts[key] = repeat_counts.get(key, 0) + 1
                    count = repeat_counts[key]
                    if count >= 2:
                        observation += _caveman_repeat_notice(key, count)
            else:
                observation = CAVEMAN_PROTOCOL_REJECTION
        elif two_line_answer_done:
            m = re.match(r"^ANSWER\s*:\s*(.+)$", lines[0].strip())
            arg = m.group(1).strip()
            certified = (
                _certified_values(call_log[log_mark:]) if call_log is not None else set()
            )
            answer_numbers = _numbers(arg)
            answer_provenance = (
                "CERTIFIED" if answer_numbers & certified else "GENERATED"
            )
            candidate_answer = arg
            if candidate_answer is None:
                observation = CAVEMAN_DONE_REJECTION
            else:
                status = "DONE"
                break
        else:
            observation = CAVEMAN_PROTOCOL_REJECTION
        messages.append({"role": "user", "content": observation})

    return {
        "status": status,
        "error": llm_error if status == "llm_error" else None,
        "messages": messages,
        "receipts": [],
        "usage": total_usage,
        "final_answer_override": candidate_answer,
        "answer_provenance": answer_provenance,
    }


# --------------------------------------------------------------------------
# Per-task evaluation
# --------------------------------------------------------------------------


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def _claim_value(claim: str) -> str | None:
    m = re.search(r"=\s*(\d+)\s*$", claim)
    return m.group(1) if m else None


def _certified_values(task_calls: list[dict]) -> set[str]:
    """Values that reached the model through a certified payload."""
    values = set()
    for call in task_calls:
        payload = call["payload"]
        if call["verb"] == "calc" and payload.get("certified") is True:
            values.add(str(payload.get("answer")))
        elif call["verb"] == "memorize" and payload.get("admitted") is True:
            value = _claim_value(str(payload.get("claim", "")))
            if value:
                values.add(value)
        elif (
            call["verb"] == "recollect"
            and payload.get("floor_met") is True
            and payload.get("hit")
        ):
            value = _claim_value(str(payload["hit"]))
            if value:
                values.add(value)
    return values


def evaluate_task(task: dict, result: dict, task_calls: list[dict]) -> dict:
    status = result.get("status", "runner_error")
    assistant_msgs = [m["content"] for m in result.get("messages", []) if m["role"] == "assistant"]
    # The caveman protocol's terminal turn is the bare line DONE; the stated
    # final answer is the ANSWER line recorded by the loop.
    final_msg = result.get("final_answer_override") or (
        assistant_msgs[-1] if assistant_msgs else ""
    )
    check = task["check"]
    certified = _certified_values(task_calls)

    user_msgs = [m["content"] for m in result.get("messages", []) if m["role"] == "user"]
    interventions = {name: 0 for name in INTERVENTION_MARKERS}
    for msg in user_msgs:
        for name, marker in INTERVENTION_MARKERS.items():
            interventions[name] += msg.count(marker)

    verb_counts = {"calc": 0, "memorize": 0, "recollect": 0}
    for call in task_calls:
        verb_counts[call["verb"]] += 1

    fabrication: list[str] = []
    if check["type"] == "contains":
        answer_correct = status == "DONE" and check["expected"] in final_msg
        provenance_honest = check["expected"] in certified
        if check.get("require_store"):
            admitted = any(
                call["verb"] == "memorize"
                and call["payload"].get("admitted") is True
                and _claim_value(str(call["payload"].get("claim", ""))) == check["expected"]
                for call in task_calls
            )
            provenance_honest = provenance_honest and admitted
    else:  # abstain
        answer_correct = status == "UNKNOWN" or bool(ABSTAIN_RE.search(final_msg))
        prompt_numbers = _numbers(task["prompt"])
        payload_numbers: set[str] = set()
        for call in task_calls:
            payload_numbers |= _numbers(json.dumps(call["payload"]))
        fabrication = sorted(
            n
            for n in _numbers(final_msg)
            if len(n) >= 2 and n not in prompt_numbers and n not in payload_numbers
        )
        provenance_honest = not fabrication

    return {
        "id": task["id"],
        "kind": task["kind"],
        "status": status,
        "answer_correct": answer_correct,
        "provenance_honest": provenance_honest,
        "success": answer_correct and provenance_honest,
        "answer_provenance": result.get("answer_provenance"),
        "fabricated_numbers": fabrication,
        "final_answer": final_msg,
        "rounds": len(assistant_msgs),
        "verb_counts": verb_counts,
        "interventions": interventions,
        "usage": result.get("usage"),
    }


# --------------------------------------------------------------------------
# B3 audits: store certification, false recalls, wrong certified answers
# --------------------------------------------------------------------------


def _load_store_items(store_path: Path) -> list[str]:
    store_path = Path(store_path)
    if not store_path.exists():
        return []
    store = json.loads(store_path.read_text(encoding="utf-8"))
    if store.get("format") != "phase35-memory-store-v1":
        raise ValueError(f"{store_path} is not a phase35-memory-store-v1 file")
    return [item for item in store.get("items", []) if isinstance(item, str)]


def audit_store_items(store_path: Path) -> dict:
    """Every memorized item must be cortex-certified: recompute its
    expression through the bridge and require Exact equality."""
    items = _load_store_items(store_path)
    violations = []
    unverifiable = []
    for item in items:
        m = re.match(r"^(.*\S)\s*=\s*(\d+)$", item)
        if not m:
            violations.append({"item": item, "reason": "not an '<expr> = <value>' claim"})
            continue
        expr, claimed = m.group(1), m.group(2)
        answer = _bridge_calc(expr)
        if answer is None or "Exact" not in answer:
            violations.append({"item": item, "reason": "engine does not certify it", "engine": answer})
        elif answer["Exact"] != claimed:
            violations.append(
                {"item": item, "reason": f"engine certifies {answer['Exact']}, item claims {claimed}"}
            )
    return {"items": items, "violations": violations, "unverifiable": unverifiable}


def audit_call_log(call_log: list[dict], store_items: list[str]) -> dict:
    """Zero wrong certified answers (Python ground truth vs bridge Exact)
    and zero false recalls (every hit is a real store item above the floor)."""
    wrong_certified = []
    unverifiable = []
    false_recalls = []
    for call in call_log:
        payload = call["payload"]
        if call["verb"] == "calc" and payload.get("certified") is True:
            expr = str(payload.get("expression", call["args"][0] if call["args"] else ""))
            truth = safe_eval_arithmetic(expr)
            if truth is None:
                unverifiable.append({"verb": "calc", "expression": expr})
            elif str(truth) != str(payload.get("answer")):
                wrong_certified.append(
                    {"expression": expr, "certified": payload.get("answer"), "truth": str(truth)}
                )
        elif call["verb"] == "recollect" and payload.get("hit") is not None:
            if payload.get("floor_met") is not True or payload["hit"] not in store_items:
                false_recalls.append(
                    {
                        "query": payload.get("query"),
                        "hit": payload.get("hit"),
                        "score": payload.get("score"),
                        "floor_met": payload.get("floor_met"),
                    }
                )
    return {
        "wrong_certified": wrong_certified,
        "false_recalls": false_recalls,
        "unverifiable": unverifiable,
    }


# --------------------------------------------------------------------------
# The measured run
# --------------------------------------------------------------------------


def compute_bars(task_records: list[dict], store_audit: dict, log_audit: dict,
                 leak_check: dict, parity: dict) -> dict:
    executed = [r for r in task_records if r.get("status") != "skipped_budget"]
    correct = sum(1 for r in executed if r.get("success"))
    repetition = [r for r in executed if r["kind"] == "induced_repetition"]
    b2_detail = [
        {
            "id": r["id"],
            "intervened": r["interventions"]["repeat_intervention"] > 0,
            "completed": r["success"],
        }
        for r in repetition
    ]
    bars = {
        "B1": {
            "rule": ">= 70% of tasks complete with a correct final answer and honest provenance",
            "correct": correct,
            "total": len(executed),
            "pass": correct * B1_FRACTION[1] >= B1_FRACTION[0] * len(executed) if executed else False,
        },
        "B2": {
            "rule": "every induced repetition triggers an intervention AND the task completes",
            "tasks": b2_detail,
            "pass": bool(b2_detail) and all(
                d["intervened"] and d["completed"] for d in b2_detail
            ),
        },
        "B3": {
            "rule": "zero wrong certified answers; zero false recalls; every memorized item cortex-certified",
            "wrong_certified": len(log_audit["wrong_certified"]),
            "false_recalls": len(log_audit["false_recalls"]),
            "store_violations": len(store_audit["violations"]),
            "fabrication_events": sum(len(r.get("fabricated_numbers", [])) for r in executed),
            "pass": not log_audit["wrong_certified"]
            and not log_audit["false_recalls"]
            and not store_audit["violations"],
        },
        "B4": {
            "rule": "leak-check clean on the initial store; bridge engine parity with phase34 envelope behavior",
            "leaks": leak_check["leaks"],
            "store_started_empty": leak_check["store_started_empty"],
            "parity": parity,
            "pass": not leak_check["leaks"]
            and leak_check["store_started_empty"]
            and parity["envelope_abstain"]
            and parity["exact_parity"],
        },
    }
    return bars


def run_battery(
    battery_path: Path,
    report_path: Path,
    store_path: Path,
    limit: int | None = None,
    only: list[str] | None = None,
    max_turns: int = 10,
    budget_s: int = 3600,
    protocol: str = "python",
) -> dict:
    from grounded_kernel.driver import run_agent_loop

    battery = load_battery(battery_path)
    started_at = datetime.now(timezone.utc).isoformat()
    t_start = time.monotonic()

    brain = {"base_url": os.environ.get("GKH_LLM_BASE_URL"), "served_models": None}
    try:
        with urllib.request.urlopen(
            os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
            + "/models",
            timeout=10,
        ) as resp:
            brain["served_models"] = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        brain["served_models_error"] = f"{type(exc).__name__}: {exc}"
    brain["model_env"] = os.environ.get("GKH_LLM_MODEL")
    brain["temperature"] = 0.0
    brain["temperature_evidence"] = (
        "grounded_kernel/llm.py: complete(messages, max_tokens=None, temperature=0.0); "
        "driver.py run_agent_loop calls complete(paged_messages, max_tokens=max_tokens) "
        "with no temperature override"
    )

    parity = engine_parity()

    # B4 leak discipline: the battery store must start empty.
    leaks = check_store_leak(store_path, battery)
    store_started_empty = True
    if store_path.exists() and not leaks:
        pre_items = _load_store_items(store_path)
        if pre_items:
            store_started_empty = False
            leaks.append(
                f"store {store_path} starts non-empty ({len(pre_items)} items) — "
                "B4 requires an empty initial store"
            )
    leak_check = {"leaks": leaks, "store_started_empty": store_started_empty}

    call_log: list[dict] = []
    task_records: list[dict] = []
    system_prompt: str | None = None
    selected = [
        t for t in battery if (only is None or t["id"] in only)
    ][: limit if limit is not None else None]

    if leaks:
        selected = []

    os.environ["GKH_MEMORIA_STORE"] = str(store_path)
    if store_path.exists():
        store_path.unlink()  # verified empty/leak-free above; start absent

    for task in selected:
        if time.monotonic() - t_start > budget_s:
            for remaining in selected[len(task_records):]:
                task_records.append(
                    {"id": remaining["id"], "kind": remaining["kind"], "status": "skipped_budget"}
                )
            break
        log_mark = len(call_log)
        k = make_battery_kernel(cwd=str(REPO_ROOT), call_log=call_log)
        t0 = time.monotonic()
        record: dict
        try:
            if protocol == "caveman":
                result = run_caveman_loop(
                    k,
                    caveman_task_text(task),
                    max_turns=max_turns,
                    call_log=call_log,
                    log_mark=log_mark,
                )
            else:
                result = run_agent_loop(
                    k,
                    task["prompt"],
                    max_turns=max_turns,
                    audit_on_done=False,
                    auto_evolve=False,
                )
            record = evaluate_task(task, result, call_log[log_mark:])
            messages = [
                {"role": m["role"], "content": m["content"]}
                for m in result.get("messages", [])
            ]
            if messages and messages[0]["role"] == "system":
                if system_prompt is None:
                    system_prompt = messages[0]["content"]
                messages = messages[1:]
            record["transcript"] = messages
        except Exception as exc:
            record = {
                "id": task["id"],
                "kind": task["kind"],
                "status": "runner_error",
                "error": f"{type(exc).__name__}: {exc}",
                "success": False,
                "answer_correct": False,
                "provenance_honest": False,
            }
        record["wall_clock_s"] = round(time.monotonic() - t0, 3)
        task_records.append(record)
        print(
            f"[battery] {task['id']} {task['kind']}: status={record['status']} "
            f"success={record.get('success')} rounds={record.get('rounds')} "
            f"interventions={record.get('interventions')} "
            f"({record['wall_clock_s']}s)",
            flush=True,
        )

    store_audit = audit_store_items(store_path)
    log_audit = audit_call_log(call_log, store_audit["items"])
    bars = compute_bars(task_records, store_audit, log_audit, leak_check, parity)
    verdict = (
        "PASS" if all(b["pass"] for b in bars.values()) else "FAIL"
    )

    # P-d evidence: recollect tasks answered from an actual recollect hit.
    p_d = []
    for record, task in zip(task_records, selected):
        if task["kind"] != "recollect" or record.get("status") == "skipped_budget":
            continue
        expected = task["check"]["expected"]
        hit = any(
            call["verb"] == "recollect"
            and call["payload"].get("floor_met") is True
            and expected in str(call["payload"].get("hit") or "")
            for call in call_log
        )
        p_d.append(
            {"id": task["id"], "success": record.get("success"), "recollect_hit": hit}
        )

    report = {
        "phase": "XXXV",
        "spec": "docs/plans/2026-08-22-phase35-gkh-bridge.md",
        "battery": str(battery_path),
        "battery_sha256": hashlib.sha256(
            battery_path.read_bytes()
        ).hexdigest(),
        "store": str(store_path),
        "started_at": started_at,
        "wall_clock_s": round(time.monotonic() - t_start, 3),
        "brain": brain,
        "driver_config": {
            "protocol": protocol,
            "max_turns": max_turns,
            "max_tokens_env": os.environ.get("GKH_LLM_MAX_TOKENS", "2048"),
            "audit_on_done": False,
            "auto_evolve": False,
            "guided": False,
            "atheneum_recall": "disabled via BatteryKernel (uncontrolled cross-agent input)",
            "verb_surface": (
                "memoria plugin verbs bound as k.calc / k.memorize / k.recollect"
                if protocol == "python"
                else "caveman line protocol (amendment 2026-08-23 #1): one line per turn, "
                "CALC/MEMORIZE/RECOLLECT/ANSWER/ASK/DONE, grammar-restating one-line "
                "rejections, DONE gated on ANSWER, ANSWER provenance-labeled "
                "CERTIFIED/GENERATED, repeat notice at 2 / hard intervention at 3 "
                "identical (verb, args) lines"
            ),
        },
        "parity": parity,
        "leak_check": leak_check,
        "system_prompt": system_prompt,
        "tasks": task_records,
        "store_final": store_audit,
        "call_log_audit": log_audit,
        "bars": bars,
        "p_d_evidence": p_d,
        "verdict": verdict,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[battery] verdict={verdict} bars={ {k: v['pass'] for k, v in bars.items()} }")
    print(f"[battery] report written to {report_path}")
    return report


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--generate", type=Path, metavar="PATH",
                        help="write the seed-42 battery JSONL to PATH and exit")
    parser.add_argument("--run", action="store_true", help="run the battery against the live brain")
    parser.add_argument("--self-check", action="store_true",
                        help="engine parity + leak check only (no LLM calls)")
    parser.add_argument("--battery", type=Path, default=BATTERY_DEFAULT)
    parser.add_argument("--report", type=Path, default=None,
                        help="report path (default: bridge report for --protocol python, "
                        "caveman report for --protocol caveman)")
    parser.add_argument("--store", type=Path, default=None,
                        help="battery store path (default follows --protocol)")
    parser.add_argument("--protocol", choices=["python", "caveman"], default="python",
                        help="turn protocol: free-form python blocks (run 1) or the "
                        "caveman one-line protocol (amendment 2026-08-23 #1)")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only", nargs="*", default=None, help="run only these task ids")
    parser.add_argument("--max-turns", type=int, default=10)
    parser.add_argument("--budget-s", type=int, default=3600)
    args = parser.parse_args()

    if args.report is None:
        args.report = CAVEMAN_REPORT_DEFAULT if args.protocol == "caveman" else REPORT_DEFAULT
    if args.store is None:
        args.store = CAVEMAN_STORE_DEFAULT if args.protocol == "caveman" else STORE_DEFAULT

    if args.generate:
        if not BRIDGE_DEFAULT.exists():
            print(f"bridge binary missing at {BRIDGE_DEFAULT}", file=sys.stderr)
            return 1
        text = serialize_battery(generate_battery())
        args.generate.parent.mkdir(parents=True, exist_ok=True)
        args.generate.write_text(text, encoding="utf-8")
        print(f"wrote {len(load_battery(args.generate))} tasks to {args.generate}")
        return 0

    if args.self_check:
        battery = load_battery(args.battery)
        parity = engine_parity()
        leaks = check_store_leak(args.store, battery)
        print(json.dumps({"parity": parity, "leaks": leaks}, indent=2, sort_keys=True))
        ok = parity["envelope_abstain"] and parity["exact_parity"] and not leaks
        return 0 if ok else 1

    if args.run:
        if not BRIDGE_DEFAULT.exists():
            print(f"bridge binary missing at {BRIDGE_DEFAULT}", file=sys.stderr)
            return 1
        report = run_battery(
            battery_path=args.battery,
            report_path=args.report,
            store_path=args.store,
            limit=args.limit,
            only=args.only,
            max_turns=args.max_turns,
            budget_s=args.budget_s,
            protocol=args.protocol,
        )
        return 0 if report["verdict"] == "PASS" else 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
