"""Agent Loop for GKH."""

import ast
import contextlib
import io
import json
import os
import tempfile
from pathlib import Path

from .kernel import VERBS
from .llm import complete, guided_complete

os.environ.setdefault("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
os.environ.setdefault("GKH_LLM_API_KEY", "none")
os.environ.setdefault("GKH_LLM_MODEL", "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")
os.environ.setdefault("GKH_LLM_MAX_TOKENS", "2048")


def _extract_code_block(text: str) -> str:
    start = text.find("```python")
    if start == -1:
        start = text.find("```")
        if start == -1:
            stripped = text.strip()
            if not stripped:
                return ""
            try:
                ast.parse(stripped)
                return stripped
            except Exception:
                return ""
        start += 3
    else:
        start += 9
    end = text.find("```", start)
    if end == -1:
        return text[start:].strip()
    return text[start:end].strip()


def _strip_think(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<thought>.*?</thought>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


class ContextPager:
    """Manages in-flight context budget, microcompaction, and topological carding for driver."""

    def __init__(self, k, max_prompt_tokens: int = 4096):
        self.k = k
        self.max_prompt_tokens = max_prompt_tokens

    def page_messages(self, messages: list[dict], current_turn: int) -> list[dict]:
        """Microcompacts older thoughts and elides bloated tool observations."""
        paged: list[dict] = []
        for idx, msg in enumerate(messages):
            role = msg["role"]
            content = msg["content"]

            # 1. Microcompaction: Strip <thought> from older assistant messages (turns > 1 turn old)
            if role == "assistant" and idx < len(messages) - 2:
                content = self._strip_thinking_blocks(content)

            # 2. Tool observation truncation if over budget
            if role == "user" and idx > 1:  # Not initial task statement
                estimated_tokens = len(content) // 4
                budget_for_obs = max(100, self.max_prompt_tokens // 2)
                if estimated_tokens > budget_for_obs:
                    limit_chars = budget_for_obs * 4
                    elided = len(content) - limit_chars
                    content = f"[...{elided} chars elided for budget...]\n" + content[-limit_chars:]

            paged.append({"role": role, "content": content})
        return paged

    def _strip_thinking_blocks(self, text: str) -> str:
        text = re.sub(r"<thought>[\s\S]*?</thought>", "", text, flags=re.DOTALL)
        return text.strip()


def run_agent_loop(
    k,
    task_statement: str,
    max_turns: int = 10,
    max_tokens: int | None = None,
    session_id: str = "default_session",
    reviewer=None,
    feedback_budget: int = 2000,
    audit_on_done: bool = True,
    guided: bool = False,
):
    """Run the GKH agent loop: model writes Python against `k`, driver executes."""
    if max_tokens is None:
        max_tokens = int(os.environ.get("GKH_LLM_MAX_TOKENS", "2048"))
    pager = ContextPager(k, max_prompt_tokens=max_tokens * 2)

    # 1. Rule recall if guided mode active
    recalled_rules = []
    rule_section = ""
    if guided and hasattr(k, "recall_rules"):
        try:
            r_resp = k.recall_rules(task_statement, top_k=3)
            if r_resp.payload.get("ok"):
                recalled_rules = r_resp.payload.get("rules", [])
        except Exception:
            pass

    if recalled_rules:
        rule_section = "\n[ACTIVE REINFORCED INVARIANTS]\n"
        for r in recalled_rules:
            rid = r.get("id", "")
            u = float(r.get("utility", 1.0))
            p_cls = r.get("pattern_class", "")
            title = r.get("title", "")
            rule_section += f"- Rule #{rid} [{p_cls}] (utility: {u:.2f}): {title}\n"
        if hasattr(k, "context_graph") and k.context_graph is not None:
            k.context_graph.set_root_invariants([r.get("title", "") for r in recalled_rules if r.get("title")])

    system_prompt = (
        "You are an agent operating the Grounded Kernel Harness (GKH). "
        "Write Python code blocks (enclosed in ```python ... ```) to execute verbs. A Kernel instance `k` is bound in your namespace. "
        "Your code will be executed. Capture results in variables or use print(). "
        "When you have found the verified answer in the codebase, output the answer and then the exact word DONE on the last line.\n"
        "If the entity, function, or answer does not exist or cannot be verified with the available verbs after searching, output the exact word UNKNOWN.\n"
        "Constraints: only the verbs on `k`, print(), and len/range/str/int/list/dict are available — "
        "open, os, subprocess, socket, eval, exec, getattr and imports are forbidden. "
        "Use k.read(path) for reading files, k.write(path, content) for writing/creating files, k.patch(path, target, replacement) for editing files, k.exec(cmd) for running build/test commands (e.g. cargo test, cargo check), k.search(pattern) for text searches, and k.investigate(symbol) for symbol definitions. "
        "Do not repeat a call that already failed; read the feedback and try something different.\n"
    )
    if rule_section:
        system_prompt += rule_section
    system_prompt += "\nAvailable verbs on `k`:\n"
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
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    for turn in range(max_turns):
        paged_messages = pager.page_messages(messages, current_turn=turn)
        if guided:
            content, err, usage, _ = guided_complete(
                paged_messages,
                task=task_statement,
                max_segments=8,
                kernel=k,
                session_id=session_id,
                task_id=task_statement,
                segment_tokens=max(128, max_tokens // 4),
            )
        else:
            content, err, usage = complete(paged_messages, max_tokens=max_tokens)
        if usage:
            total_usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
            total_usage["completion_tokens"] += usage.get("completion_tokens", 0)
            total_usage["total_tokens"] += usage.get("total_tokens", 0)
        if err:
            status = "llm_error"
            llm_error = err
            break

        messages.append({"role": "assistant", "content": content})

        # DONE is terminal: check after stripping think blocks so thoughts do not hide DONE
        cleaned = _strip_think(content)
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        last_line = lines[-1] if lines else ""
        
        if last_line == "DONE" or "DONE" in lines:
            status = "DONE"
            break
        if last_line == "UNKNOWN" or "UNKNOWN" in lines:
            status = "UNKNOWN"
            break
            
        code = _extract_code_block(cleaned or content)
        if not code:
            messages.append({"role": "user", "content": "No executable Python code block found. Please write code enclosed in ```python ... ``` or output DONE / UNKNOWN if finished."})
            continue

        if code in executed_code:
            messages.append({"role": "user", "content":
                f"You already executed this exact code block on turn {executed_code[code]} and it did not advance the task. "
                "Do something different, or answer DONE / UNKNOWN if the entity does not exist."})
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
        if audit_on_done:
            try:
                verify_resp = k.verify(scope="narrow")
                all_receipts.extend(verify_resp.provenance.commands)

                audit_resp = k.audit_pair(k._cwd, task_statement, claims=None, reviewer=reviewer)
                all_receipts.extend(audit_resp.provenance.commands)
                verdict = audit_resp.payload.get("verdict", "INCONCLUSIVE")

                k.ledger_append(session_id, "agent_loop", verdict, {"messages": messages}, all_receipts)
            except Exception as e:
                accounting_error = f"{type(e).__name__}: {e}"

        # Settle rule interventions and outcomes if guided mode was active
        if guided and hasattr(k, "settle_interventions"):
            try:
                task_verdict = verdict if status == "DONE" else "FAIL"
                k.settle_interventions(task_statement, verdict=task_verdict)
                if task_verdict == "PASS":
                    for r in recalled_rules:
                        rid = r.get("id")
                        if rid is not None:
                            k.rule_outcome(rid, helped=True)
                elif task_verdict == "FAIL":
                    for r in recalled_rules:
                        rid = r.get("id")
                        if rid is not None:
                            k.rule_outcome(rid, helped=False)
            except Exception:
                pass

        return {
            "status": "DONE",
            "verdict": verdict,
            "accounting_error": accounting_error,
            "messages": messages,
            "receipts": all_receipts,
            "usage": total_usage,
        }
    else:
        # Settle rule interventions as failed if loop terminated without DONE
        if guided and hasattr(k, "settle_interventions"):
            try:
                k.settle_interventions(task_statement, verdict="FAIL")
                for r in recalled_rules:
                    rid = r.get("id")
                    if rid is not None:
                        k.rule_outcome(rid, helped=False)
            except Exception:
                pass

        return {
            "status": status,
            "error": llm_error,
            "messages": messages,
            "receipts": all_receipts,
            "usage": total_usage,
        }

