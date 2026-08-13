"""Agent Loop for GKH."""

import ast
import contextlib
import io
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
        "When you are finished, output the exact word DONE.\n"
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

    for turn in range(max_turns):
        content, err = complete(messages, max_tokens=max_tokens)
        if err:
            status = "llm_error"
            llm_error = err
            break

        messages.append({"role": "assistant", "content": content})

        # DONE is terminal only as the final non-empty line, so a code block
        # containing the token "DONE" cannot end the loop early.
        last_line = next((ln.strip() for ln in reversed(content.splitlines()) if ln.strip()), "")
        if last_line == "DONE":
            status = "DONE"
            break
            
        code = _extract_code_block(content)
        if not code:
            messages.append({"role": "user", "content": "No code block found. Please write a Python code block."})
            continue
            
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
            
            with contextlib.redirect_stdout(out):
                exec(code, {"__builtins__": {}}, namespace)
            
            res_str = out.getvalue()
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
        verify_resp = k.verify(scope="narrow")
        all_receipts.extend(verify_resp.provenance.commands)

        audit_resp = k.audit_pair(k._cwd, task_statement, claims=None, reviewer=reviewer)
        all_receipts.extend(audit_resp.provenance.commands)

        k.ledger_append(session_id, "agent_loop", audit_resp.payload.get("verdict", "INCONCLUSIVE"), {"messages": messages}, all_receipts)

        return {
            "status": "DONE",
            "verdict": audit_resp.payload.get("verdict", "INCONCLUSIVE"),
            "messages": messages,
            "receipts": all_receipts
        }
    else:
        return {
            "status": status,
            "error": llm_error,
            "messages": messages,
            "receipts": all_receipts
        }
