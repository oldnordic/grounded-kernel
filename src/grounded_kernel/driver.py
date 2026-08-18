"""Agent Loop for GKH."""

import ast
import contextlib
import io
import json
import tempfile
from pathlib import Path

from .kernel import VERBS
from .llm import complete


def _extract_code_block(text: str) -> str:
    start = text.find("```python")
    if start == -1:
        start = text.find("```")
        if start == -1:
            return text.strip()
        start += 3
    else:
        start += 9
    end = text.find("```", start)
    if end == -1:
        return text[start:].strip()
    return text[start:end].strip()


def run_agent_loop(k, task_statement: str, max_turns: int = 10, max_tokens: int = 1024, session_id: str = "default_session", reviewer=None, feedback_budget: int = 2000):
    """Run the GKH agent loop: model writes Python against `k`, driver executes.

    Each turn the model's code block is scanned by the security auditor, then
    executed in a restricted namespace (guard rail, not a security boundary).
    The loop ends when the model's final non-empty line is exactly DONE, on
    max_turns exhaustion, or on an LLM transport error. Execution feedback is
    truncated to feedback_budget chars with an explicit marker (token-cheap
    pillar). On DONE the driver runs the verify gate and the auditor pair,
    then appends the session to the verdict ledger.
    """
    system_prompt = (
        "You are an agent operating the Grounded Kernel Harness (GKH). "
        "Write Python code blocks to execute verbs. A Kernel instance `k` is bound in your namespace. "
        "Your code will be executed. Capture results in variables or use print(). "
        "When you are finished, output the exact word DONE. "
        "If the answer cannot be obtained with the available verbs, output the exact word UNKNOWN.\n"
        "Constraints: only the verbs on `k`, print(), and len/range/str/int/list/dict are available — "
        "open, os, subprocess, socket, eval, exec, getattr and imports are forbidden. "
        "Verb arguments are SYMBOL names (e.g. k.investigate(\"complete\")), never file paths. "
        "Do not repeat a call that already failed; read the feedback and try something different.\n"
        "Available verbs on `k`:\n"
    )
    for verb, desc in VERBS.items():
        system_prompt += f"- {desc}\n"
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": task_statement}
    ]
    
    all_receipts = []
    status = "max_turns_exhausted"
    llm_error = None
    executed_code = {}  # code block -> turn number, for repetition detection

    for turn in range(max_turns):
        content, err, _ = complete(messages, max_tokens=max_tokens)
        if err:
            status = "llm_error"
            llm_error = err
            break

        messages.append({"role": "assistant", "content": content})

        # DONE is terminal only as the final non-empty line, so a code block
        # containing the token "DONE" cannot end the loop early.
        # UNKNOWN is the terminal abstention: the task instruction offers it as
        # an honest exit, so it must end the loop — otherwise it is exec'd as
        # code, NameErrors, and the model is pressured to guess instead.
        last_line = next((ln.strip() for ln in reversed(content.splitlines()) if ln.strip()), "")
        if last_line == "DONE":
            status = "DONE"
            break
        if last_line == "UNKNOWN":
            status = "UNKNOWN"
            break
            
        code = _extract_code_block(content)
        if not code:
            messages.append({"role": "user", "content": "No code block found. Please write a Python code block."})
            continue

        if code in executed_code:
            messages.append({"role": "user", "content":
                f"You already executed this exact code block on turn {executed_code[code]} and it did not advance the task. "
                "Do something different, or answer DONE / UNKNOWN."})
            continue
        executed_code[code] = turn
            
        # Security scan
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td) / "turn.py"
            tp.write_text(code, encoding="utf-8")
            sec_resp = k.audit_security(td)
            all_receipts.extend(sec_resp.provenance.commands)
            
            if sec_resp.payload.get("verdict") == "FAIL" or sec_resp.payload.get("warnings"):
                err_msg = "Security audit tripped on your code block. It was rejected.\n"
                if sec_resp.payload.get("failures"):
                    err_msg += "Failures: " + str(sec_resp.payload.get("failures")) + "\n"
                if sec_resp.payload.get("warnings"):
                    err_msg += "Warnings: " + str(sec_resp.payload.get("warnings"))
                messages.append({"role": "user", "content": err_msg})
                continue
                
        # Sandboxed execution
        out = io.StringIO()
        namespace = {"k": k, "print": print, "len": len, "range": range, "str": str, "int": int, "list": list, "dict": dict}
        
        try:
            tree = ast.parse(code)
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
                    raise ValueError(f"Dunder attribute access '{node.attr}' is forbidden.")
                if isinstance(node, ast.Name) and node.id in ("os", "subprocess", "socket", "open", "eval", "exec", "getattr", "setattr", "delattr"):
                    raise ValueError(f"Name '{node.id}' is forbidden.")

            # Auto-observe: models routinely call a verb as a bare expression
            # and never print() it, which leaves them blind (feedback was
            # "no output"). If the last statement is an expression, capture it
            # and surface its payload when the block printed nothing itself.
            auto_observe = False
            if tree.body and isinstance(tree.body[-1], ast.Expr):
                tree.body[-1] = ast.Assign(
                    targets=[ast.Name(id="_gk_last", ctx=ast.Store())],
                    value=tree.body[-1].value,
                )
                ast.fix_missing_locations(tree)
                auto_observe = True

            with contextlib.redirect_stdout(out):
                exec(compile(tree, "<turn>", "exec"), {"__builtins__": {}}, namespace)

            res_str = out.getvalue()
            if not res_str and auto_observe:
                val = namespace.get("_gk_last")
                if val is not None:
                    payload = getattr(val, "payload", val)
                    res_str = payload if isinstance(payload, str) else json.dumps(payload, indent=2, default=str)
            if not res_str:
                res_str = "Executed successfully, no output."
            if len(res_str) > feedback_budget:
                dropped = len(res_str) - feedback_budget
                res_str = res_str[:feedback_budget] + f"\n[truncated: {dropped} chars dropped]"

            messages.append({"role": "user", "content": res_str})
        except Exception as e:
            res_str = f"Execution failed: {type(e).__name__}: {str(e)}"
            messages.append({"role": "user", "content": res_str})

    # Post-loop
    if status == "DONE":
        # Accounting (verify/audit/ledger) must never destroy a completed run:
        # a failure here is recorded, not raised.
        accounting_error = None
        verdict = "INCONCLUSIVE"
        try:
            verify_resp = k.verify(scope="narrow")
            all_receipts.extend(verify_resp.provenance.commands)

            audit_resp = k.audit_pair(k._cwd, task_statement, claims=None, reviewer=reviewer)
            all_receipts.extend(audit_resp.provenance.commands)
            verdict = audit_resp.payload.get("verdict", "INCONCLUSIVE")

            k.ledger_append(session_id, "agent_loop", verdict, {"messages": messages}, all_receipts)
        except Exception as e:
            accounting_error = f"{type(e).__name__}: {e}"

        return {
            "status": "DONE",
            "verdict": verdict,
            "accounting_error": accounting_error,
            "messages": messages,
            "receipts": all_receipts,
        }
    else:
        return {
            "status": status,
            "error": llm_error,
            "messages": messages,
            "receipts": all_receipts
        }
