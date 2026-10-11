"""Agent Loop for GKH."""

import ast
import contextlib
import inspect
import io
import json
import os
import re
import signal
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

class InProcessTimeout(Exception):
    """Raised when in-process Python code block exceeds its execution deadline."""

from .compaction import build_compaction_engine, is_context_overflow
from .context_graph import MechanicalTaskLedger
from .delta import WorkingTreeDeltaTracker
from .events import EventBus, PreStepEvent, PreExecuteEvent, PostExecuteEvent, PostVerifyEvent
from .guards import ToolTimeout, build_interceptor_guards
from .harness_telemetry import HarnessTelemetryEmitter
from .hooks import Block, HookBus
from .kernel import VERBS
from .llm import complete, guided_complete, is_local_endpoint, probe_server_context_window, resolve_llm_config
from .plugins.router_shadow import extract_verb, log_shadow_prediction
from .tool_schemas import PHASE_VERBS, get_phase_tools

PHASE_REASONING_EFFORTS = {
    "INVESTIGATOR": "low",
    "DIRECTOR": "medium",
    "MUTATOR": "high",
    "QA": "medium",
}


def get_phase_reasoning_effort(phase: str) -> str:
    """Returns phase-graded reasoning effort: low for Investigator (reading/mapping),
    medium for Director/QA, high for Mutator (math/code derivation).
    Can be overridden globally via GKH_LLM_REASONING_EFFORT.
    """
    if "GKH_LLM_REASONING_EFFORT" in os.environ:
        return os.environ["GKH_LLM_REASONING_EFFORT"]
    return PHASE_REASONING_EFFORTS.get((phase or "").upper(), "medium")


def _parse_tool_args(raw: Any) -> tuple[dict, str | None]:
    """Tolerant parse of native tool-call arguments.

    Local models routinely emit JSON with RAW control characters (unescaped
    newlines inside file contents) — strict json.loads rejects those. Order:
    strict JSON → strict=False (allows control chars) → ast.literal_eval →
    {} with a diagnostic describing what actually failed, so a silent parse
    failure doesn't surface to the model as a misleading "missing required
    argument" TypeError (the run-8 failure: k.write(path, content) silently
    became k.write(), and the model had no way to tell parsing failed from
    "I forgot the arguments").

    Returns (parsed_dict, diagnostic). diagnostic is None on clean success.
    """
    if isinstance(raw, dict):
        return raw, None
    if not isinstance(raw, str):
        return {}, None
    try:
        return json.loads(raw), None
    except Exception:
        pass
    try:
        return json.loads(raw, strict=False), None
    except Exception:
        pass
    try:
        import ast
        parsed = ast.literal_eval(raw)
        if isinstance(parsed, dict):
            return parsed, None
    except Exception:
        pass
    truncated_hint = (
        "" if raw.rstrip().endswith(("}", "]"))
        else " Does not end in '}' or ']' — looks truncated, possibly cut off by the completion token limit mid-call."
    )
    diagnostic = (
        f"Tool-call arguments failed to parse as JSON or a Python literal dict "
        f"(tried strict JSON, JSON with control chars allowed, and ast.literal_eval — all failed)."
        f"{truncated_hint} Raw length: {len(raw)} chars. "
        f"Raw head: {raw[:200]!r}{' ... ' + repr(raw[-100:]) if len(raw) > 300 else ''}"
    )
    return {}, diagnostic


KWARG_ALIASES = {
    "file": "path",
    "file_path": "path",
    "filename": "path",
    "start_line": "start",
    "end_line": "end",
    "target": "search",
    "target_str": "search",
    "replacement": "replace",
    "replacement_str": "replace",
    "command": "cmd",
}


def normalize_verb_kwargs(verb_name: str, kwargs: dict) -> dict:
    """Normalizes natural parameter aliases across verbs."""
    normalized = {}
    for k, v in kwargs.items():
        if verb_name == "patch" and k in ("search", "replace"):
            target_key = "target" if k == "search" else "replacement"
            normalized[target_key] = v
        elif verb_name == "patch" and k in ("target", "replacement"):
            normalized[k] = v
        elif verb_name == "edit" and k in ("target", "replacement"):
            target_key = "search" if k == "target" else "replace"
            normalized[target_key] = v
        else:
            normalized[KWARG_ALIASES.get(k, k)] = v
    return normalized


def format_surgical_error_hint(exc: Exception, context: str = "") -> str:
    """Formats concise, 1-2 line actionable error guidance without stack trace noise."""
    exc_type = type(exc).__name__
    exc_msg = str(exc).strip()
    ctx_str = f" in {context}" if context else ""
    if isinstance(exc, (KeyError, IndexError, TypeError, AttributeError)):
        return f"[Surgical Hint] {exc_type}{ctx_str}: {exc_msg}. Check parameter names and types."
    if isinstance(exc, FileNotFoundError):
        return f"[Surgical Hint] File not found{ctx_str}: {exc_msg}. Use k.search to verify path."
    return f"[Surgical Hint] Execution error{ctx_str}: {exc_type}: {exc_msg}"


class ToolBlocked(Exception):
    """Raised when a ``tools/execute`` hook vetoes a tool call before it runs."""

    def __init__(self, verb_name: str, reason: str) -> None:
        super().__init__(f"Tool '{verb_name}' blocked: {reason}")
        self.verb_name = verb_name
        self.reason = reason


def _run_through_hooks(k, verb_name: str, arguments: dict, invoke: Callable[[dict], Any]) -> Any:
    """Route one verb invocation through ``waterfall("tools/execute")``.

    ``invoke(arguments)`` performs the real call with the (possibly
    listener-enriched) arguments. A ``Block`` veto raises ``ToolBlocked``
    before the verb runs. Kernels without a real HookBus (test doubles)
    invoke directly.
    """
    hook_bus = getattr(k, "hook_bus", None)
    if not isinstance(hook_bus, HookBus):
        return invoke(arguments)
    result = hook_bus.waterfall(
        "tools/execute",
        {"verb": verb_name, "args": arguments},
        lambda payload: invoke(payload["args"]),
    )
    if isinstance(result, Block):
        raise ToolBlocked(verb_name, result.reason)
    return result


def execute_tool_call(k, verb_name: str, args: Any) -> Any:
    """Executes a single native tool call against the Kernel instance in-process.

    The call is routed through ``waterfall("tools/execute")`` on the kernel's
    HookBus: listeners receive ``{"verb", "args"}`` and may enrich the args or
    veto with ``Block`` (raised here as ``ToolBlocked``).
    """
    if not hasattr(k, verb_name):
        raise ValueError(f"Unknown kernel verb: '{verb_name}'")
    method = getattr(k, verb_name)
    parsed, diagnostic = _parse_tool_args(args)
    if diagnostic:
        raise ValueError(diagnostic)
    norm_args = normalize_verb_kwargs(verb_name, parsed)
    return _run_through_hooks(k, verb_name, norm_args, lambda a: method(**a))


def _ts() -> str:
    """Timestamp prefix for driver log lines, so a hang can be diagnosed
    from the log alone (last-line time vs now) without cross-referencing
    file mtimes by hand."""
    return datetime.now().strftime("%H:%M:%S")


# F6 (live incident 2026-09-02): a long-lived llama.cpp server degraded and
# emitted literal control tokens (e.g. <|mask_start|>thinking...) in place of
# usable output; agents fought the broken backend for hours. Conservative set -
# these tokens never appear in legitimate completion text.
CONTROL_TOKEN_LEAKS = ("<|mask_start|>", "<|mask_end|>", "<|endoftext|>")


def _detect_control_token_leak(content: str) -> str | None:
    """Return the first leaked control token found in a raw LLM response, else None."""
    for token in CONTROL_TOKEN_LEAKS:
        if token in content:
            return token
    return None


def _commands_equivalent(a: str, b: str) -> bool:
    """Loose equality for matching a model-run k.exec command against the
    episode's verify_cmd: all whitespace runs collapse, and `python` /
    `python3` are treated as interchangeable ONLY when directly followed by
    `-m` (module invocation, where both names resolve to the same interpreter
    family). Deliberately no path canonicalization or flag reordering: a
    missed match just means no auto-close, never a wrong one.
    """
    def _norm(cmd: str) -> str:
        tokens = cmd.split()
        if len(tokens) >= 2 and tokens[0] in ("python", "python3") and tokens[1] == "-m":
            tokens[0] = "python"
        return " ".join(tokens)
    return _norm(a) == _norm(b)


class _RecordingKernelProxy:
    """Sandbox proxy around the Kernel: delegates every attribute and records
    (verb_name, response) for each call, so the driver can ground episode
    completion on verb receipts (payloads) instead of the model's prose -
    the same receipts-over-prose philosophy as verify-on-DONE.
    """
    def __init__(self, kernel):
        self._kernel = kernel
        self.calls = []

    def __getattr__(self, name):
        attr = getattr(self._kernel, name)
        if not callable(attr):
            return attr
        def _recorded(*args, **kwargs):
            try:
                bound = inspect.signature(attr).bind(*args, **kwargs)
            except (TypeError, ValueError):
                # Unbindable call (wrong arity) or an uninspectable callable:
                # call directly so the real TypeError reaches the model.
                resp = attr(*args, **kwargs)
            else:
                def invoke(arguments: dict) -> Any:
                    bound.arguments = arguments
                    return attr(*bound.args, **bound.kwargs)

                resp = _run_through_hooks(self._kernel, name, dict(bound.arguments), invoke)
            self.calls.append((name, resp))
            return resp
        return _recorded


def _observe_verb_result(verb_name, payload, verify_cmd, workspace_modified):
    """F4 receipt-grounded auto-close tracking. Returns (workspace_modified, auto_close).

    In `gkh run --verify-cmd X` the episode contract IS "make X pass", so when
    the model itself runs the verify command via k.exec and it exits 0 AFTER a
    workspace-modifying verb (k.patch/k.edit/k.write) succeeded, the episode is
    done: the green receipt is stronger evidence than a prose DONE claim, and
    the DONE claim becomes optional ceremony rather than the only close path.
    The workspace-modification requirement is the do-nothing-generation guard
    (cf. commit da0a22cb51): on an already-green workspace a green run proves
    nothing about the episode's work. verify_cmd is never re-run by the driver
    here - we only react when the model runs the verify command itself.
    """
    if not isinstance(payload, dict):
        return workspace_modified, False
    if verb_name in ("patch", "edit") and payload.get("patched") is True:
        return True, False
    if verb_name == "write" and payload.get("written") is True:
        return True, False
    if (
        verb_name == "exec"
        and verify_cmd
        and workspace_modified
        and payload.get("returncode") == 0
        and _commands_equivalent(str(payload.get("command") or ""), verify_cmd)
    ):
        return workspace_modified, True
    return workspace_modified, False

os.environ.setdefault("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
os.environ.setdefault("GKH_LLM_API_KEY", "none")
os.environ.setdefault("GKH_LLM_MODEL", "/home/feanor/Projects/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")
os.environ.setdefault("GKH_LLM_MAX_TOKENS", "2048")


def _extract_code_block(text: str) -> str:
    # If a harness rule intervention occurred in this turn, prioritize the code block following the intervention
    if "[HARNESS RULE" in text:
        rule_pos = text.rfind("[HARNESS RULE")
        after_rule = text[rule_pos:]
        cand = _extract_code_block_raw(after_rule)
        if cand:
            return cand
    return _extract_code_block_raw(text)


def _extract_code_block_raw(text: str) -> str:
    # 1. Try finding ```python ... ```
    start = text.find("```python")
    if start != -1:
        start += 9
        end = text.rfind("```")
        if end > start:
            candidate = text[start:end].strip()
            try:
                ast.parse(candidate)
                return candidate
            except Exception:
                pass
        pos = start
        while True:
            end = text.find("```", pos)
            if end == -1:
                candidate = text[start:].strip()
                try:
                    ast.parse(candidate)
                    return candidate
                except Exception:
                    break
            candidate = text[start:end].strip()
            try:
                ast.parse(candidate)
                return candidate
            except Exception:
                pos = end + 3
                continue

    # 2. Try generic ``` ... ```
    start = text.find("```")
    if start != -1:
        start += 3
        end = text.rfind("```")
        if end > start:
            candidate = text[start:end].strip()
            try:
                ast.parse(candidate)
                return candidate
            except Exception:
                pass

    # 3. Fallback: Parse Hermes/Qwen XML tool_call markup (<tool_call><function=NAME><parameter=KEY>VALUE</parameter></function></tool_call>)
    xml_code = _extract_xml_tool_calls(text)
    if xml_code:
        return xml_code

    # 4. Fallback to bare text if valid AST and not a terminal token or bare identifier
    stripped = text.strip()
    if stripped and not stripped.startswith("DONE") and not stripped.startswith("UNKNOWN"):
        try:
            parsed = ast.parse(stripped)
            # Ensure it contains actual executable statements/calls, not just a bare Name/Constant
            if any(not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, (ast.Name, ast.Constant)) for stmt in parsed.body):
                return stripped
        except Exception:
            pass

    # 5. Fallback: If model wrote a non-python code block targeting a file (e.g. ```rust ... ```)
    m = re.search(r"```(?:rust|toml|json|yaml|c|cpp|rs)\s*\n(.*?)(?:\n```|$)", text, re.DOTALL)
    if m:
        file_m = re.search(r"[`'\"]([a-zA-Z0-9_\-./]+\.(?:rs|toml|json|yaml|c|cpp|py|txt))[`'\"]", text[:m.start()])
        if file_m:
            target_file = file_m.group(1)
            content_code = m.group(1).strip()
            if content_code:
                return f"k.write({target_file!r}, {content_code!r})\nk.exec('cargo check')"

    return ""


def _extract_xml_tool_calls(text: str) -> str:
    """Extract Hermes/Qwen-style XML tool calls into executable Python sandbox statements.

    Handles single and multiple <tool_call><function=NAME><parameter=KEY>VALUE</parameter></function></tool_call>
    blocks, with or without attribute quotes, mapping them directly to sandbox verbs (e.g. k.read, k.exec).
    """
    if "<tool_call" not in text:
        return ""

    statements = []
    call_blocks = re.findall(r"<tool_call>(.*?)(?:</tool_call>|$)", text, flags=re.DOTALL)
    for block in call_blocks:
        block = block.strip()
        if not block:
            continue

        fn_match = re.search(
            r"<function(?:=([a-zA-Z0-9_\.]+)|(?:\s+name=[\"']?([a-zA-Z0-9_\.]+)[\"']?))\s*>(.*?)(?:</function>|$)",
            block,
            flags=re.DOTALL,
        )
        if not fn_match:
            continue

        fn_name = (fn_match.group(1) or fn_match.group(2) or "").strip()
        fn_body = fn_match.group(3)
        if not fn_name:
            continue

        # Normalize verb name: 'read' -> 'k.read', 'k.read' -> 'k.read'
        if not fn_name.startswith("k.") and not fn_name.startswith("k_"):
            call_name = f"k.{fn_name}"
        else:
            call_name = fn_name

        params = re.findall(
            r"<parameter(?:=([a-zA-Z0-9_\.]+)|(?:\s+name=[\"']?([a-zA-Z0-9_\.]+)[\"']?))\s*>(.*?)</parameter>",
            fn_body,
            flags=re.DOTALL,
        )

        arg_strs = []
        for g1, g2, val in params:
            key = (g1 or g2 or "").strip()
            if not key:
                continue
            val = val.strip()
            if val.isdigit() or (val.startswith("-") and val[1:].isdigit()):
                arg_strs.append(f"{key}={int(val)}")
            elif val.lower() == "true":
                arg_strs.append(f"{key}=True")
            elif val.lower() == "false":
                arg_strs.append(f"{key}=False")
            elif val.lower() in ("none", "null"):
                arg_strs.append(f"{key}=None")
            else:
                arg_strs.append(f"{key}={val!r}")

        call_stmt = f"{call_name}({', '.join(arg_strs)})"
        statements.append(call_stmt)

    if statements:
        combined = "\n".join(statements)
        try:
            ast.parse(combined)
            return combined
        except Exception:
            pass

    return ""


def _strip_think(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<thought>.*?</thought>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def persist_generation_transcript(
    workspace_root: str | Path,
    campaign_id: str,
    generation: int,
    messages: list[dict],
    compaction_events: list[dict] | None = None,
    gcot_interventions: list[dict] | None = None,
) -> Path:
    """Persist per-generation transcript, compaction events, and GCOT intervention markers to transcripts/<campaign_id>/gen_NNN.jsonl."""
    transcripts_dir = Path(workspace_root) / "transcripts" / str(campaign_id)
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    out_path = transcripts_dir / f"gen_{generation:03d}.jsonl"

    entries = []
    for idx, m in enumerate(messages):
        role = m.get("role", "unknown")
        content = str(m.get("content", ""))
        entries.append({
            "role": role,
            "content": content,
            "turn": idx,
            "estimated_tokens": max(1, len(content) // 4),
        })

    if compaction_events:
        for ce in compaction_events:
            entries.append(ce)

    if gcot_interventions:
        for gi in gcot_interventions:
            marker = dict(gi)
            marker["type"] = "gcot_intervention"
            entries.append(marker)

    with open(out_path, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return out_path


class GCOTPostSteerWatcher:
    """Tracks GCOT interventions and watches the subsequent 3 turns to classify outcomes.

    Outcome classifications:
    - effective: The steered-against behavior stopped within the 3-turn watch window.
    - ignored: The steered-against behavior persisted/reoccurred within 3 turns.
    - exhausted: The episode ended before 3 turns elapsed while the intervention was still pending.
    """

    def __init__(self, campaign_id: str | None = None, generation: int | None = None, event_bus: Any | None = None) -> None:
        self.campaign_id = campaign_id
        self.generation = generation
        self.event_bus = event_bus
        self.interventions: list[dict[str, Any]] = []

    def record_intervention(
        self,
        detector_name: str,
        turn: int,
        pattern: str = "",
        steer: str = "",
        target_path: str | None = None,
    ) -> dict[str, Any]:
        entry = {
            "detector": detector_name,
            "turn": turn,
            "pattern": pattern[:200] if pattern else "",
            "steer": steer[:300] if steer else "",
            "target_path": target_path,
            "outcome": "pending",
            "turns_watched": 0,
            "max_watch_turns": 3,
        }
        self.interventions.append(entry)

        # Emit typed lifecycle event if bus available
        if self.event_bus is not None:
            try:
                from .events import GCOTInterventionEvent
                self.event_bus.emit(
                    GCOTInterventionEvent(
                        detector_name=detector_name,
                        turn=turn,
                        matched_pattern=pattern[:200] if pattern else "",
                        steer_text=steer[:300] if steer else "",
                        campaign_id=self.campaign_id,
                        generation=self.generation,
                        outcome="pending",
                    )
                )
            except Exception:
                pass
        return entry

    def advance_turn(
        self,
        turn: int,
        assistant_code: str = "",
        assistant_text: str = "",
    ) -> None:
        """Evaluates pending interventions against the actions taken in this turn."""
        has_patch = "k.patch(" in assistant_code
        for iv in self.interventions:
            if iv["outcome"] != "pending":
                continue

            # Don't evaluate on the exact turn the intervention was injected
            if turn <= iv["turn"]:
                continue

            iv["turns_watched"] += 1
            det = iv["detector"]

            # Evaluate behavioral resolution vs recurrence
            if det in ("commit_mandate", "mandate"):
                if has_patch:
                    iv["outcome"] = "effective"
                elif iv["turns_watched"] >= iv["max_watch_turns"]:
                    iv["outcome"] = "ignored"

            elif det in ("repeat_read", "read_hesitation", "post_compaction_amnesia", "amnesia"):
                target_p = iv.get("target_path")
                re_read = False
                if target_p:
                    if f"'{target_p}'" in assistant_code or f'"{target_p}"' in assistant_code:
                        re_read = True
                else:
                    if "k.read(" in assistant_code and not has_patch:
                        re_read = True

                if re_read:
                    iv["outcome"] = "ignored"
                elif iv["turns_watched"] >= iv["max_watch_turns"]:
                    iv["outcome"] = "effective"

            elif det in ("defer_work", "skip_the_test", "moved_bar", "assumption_without_evidence", "loop_stall"):
                pattern = iv.get("pattern", "")
                if pattern and pattern.lower() in assistant_text.lower():
                    iv["outcome"] = "ignored"
                elif iv["turns_watched"] >= iv["max_watch_turns"]:
                    iv["outcome"] = "effective"

            else:
                if iv["turns_watched"] >= iv["max_watch_turns"]:
                    iv["outcome"] = "effective"

    def finalize(self) -> list[dict[str, Any]]:
        """Converts any remaining pending interventions to exhausted."""
        for iv in self.interventions:
            if iv["outcome"] == "pending":
                iv["outcome"] = "exhausted"
        return self.interventions

    def get_ignored_count(self) -> int:
        return sum(1 for iv in self.interventions if iv["outcome"] == "ignored")

    def check_stage3_directive(self, turn: int) -> str | None:
        if self.get_ignored_count() >= 2:
            return (
                f"\n\n[HARNESS HARD DIRECTIVE (Turn {turn})]: You have ignored 2 prior harness interventions. "
                f"STOP investigating. Construct and apply the best patch possible with your current knowledge using `k.patch(...)`, "
                f"or declare INCONCLUSIVE. Spend every remaining step on the patch itself."
            )
        return None


class ContextPager:
    """Manages in-flight context budget, proactive microcompaction, and topological carding for driver."""

    def __init__(self, k, max_prompt_tokens: int | None = None):
        self.k = k
        if max_prompt_tokens is not None:
            self.max_prompt_tokens = max_prompt_tokens
        elif "GKH_CTX_BUDGET_TOKENS" in os.environ:
            self.max_prompt_tokens = int(os.environ["GKH_CTX_BUDGET_TOKENS"])
        else:
            server_n_ctx = probe_server_context_window()
            if server_n_ctx is not None:
                # Reserve 25% of the server context window for generation + safety margin
                self.max_prompt_tokens = int(server_n_ctx * 0.75)
            elif is_local_endpoint():
                self.max_prompt_tokens = 24000  # 75% of standard 32k local context
            else:
                self.max_prompt_tokens = 48000
        self.compaction_events: list[dict] = []
        self.mandates_injected: int = 0

    def page_messages(self, messages: list[dict], current_turn: int) -> list[dict]:
        """Size-triggered compaction: full fidelity while prompt fits attention budget."""
        estimated_total_tokens = sum(len(str(m.get("content", ""))) // 4 for m in messages)

        if estimated_total_tokens <= self.max_prompt_tokens:
            # Below attention budget: true full fidelity, including the model's own
            # <think> reasoning from prior turns. Stripping it here (as this branch
            # used to, unconditionally) reduces the model to re-deriving its own
            # conclusions every turn even when there is no budget pressure at all -
            # the same mechanism OpenAI's own ARC-AGI-3 writeup credits for a
            # 13.3%->38.3% score jump when reasoning was retained across turns
            # instead of discarded. Only compact (strip/summarize) once actually
            # over budget, below.
            return [{"role": m["role"], "content": m["content"]} for m in messages]

        if len(messages) <= 4:
            paged = []
            for idx, msg in enumerate(messages):
                content = msg["content"]
                if msg["role"] == "assistant" and idx < len(messages) - 2:
                    content = self._strip_thinking_blocks(content)
                if msg["role"] == "user" and idx > 1:
                    content = self._truncate_heavy_observation(content)
                paged.append({"role": msg["role"], "content": content})
            return paged

        # For messages exceeding budget:
        paged = []
        paged.append(messages[0])
        paged.append(messages[1])

        # Intermediate turns (idx 2 to len(messages)-3): compact into structured history card
        intermediate_turns = messages[2:-2]
        
        # Record intermediate turns into cold store graph
        if hasattr(self.k, "cold_store") and self.k.cold_store:
            for i in range(0, len(intermediate_turns) - 1, 2):
                asst_m = intermediate_turns[i]
                user_m = intermediate_turns[i + 1] if i + 1 < len(intermediate_turns) else {"content": ""}
                turn_num = 1 + (i // 2)
                self.k.cold_store.record_turn(asst_m.get("content", ""), user_m.get("content", ""), turn=turn_num)

        summary_items: list[dict] = []
        for m in intermediate_turns:
            r = m["role"]
            c = m["content"]
            if r == "assistant":
                # Compact the reasoning instead of discarding it outright - same
                # tactic as summarizing the action below. A card with only the
                # action and none of the "why" forces the model to re-derive its
                # own rationale from scratch on every later turn.
                thought_m = re.search(r"<thought>([\s\S]*?)</thought>", c)
                why = thought_m.group(1).strip()[:120] if thought_m else ""
                c_clean = self._strip_thinking_blocks(c)
                code_m = re.findall(r"```python\s*([\s\S]*?)\s*```", c_clean)
                action = f"[Executed Code]:\n{code_m[0].strip()}" if code_m else f"[Plan]: {c_clean[:180]}"
                text = f"[Why]: {why}\n{action}" if why else action
                summary_items.append({"type": "text", "text": text})
            elif r == "user":
                data = None
                try:
                    data = json.loads(c)
                except Exception:
                    if "{" in c and "}" in c:
                        start_idx = c.find("{")
                        end_idx = c.rfind("}")
                        if end_idx > start_idx:
                            try:
                                data = json.loads(c[start_idx : end_idx + 1])
                            except Exception:
                                pass

                if isinstance(data, dict):
                    path = data.get("path")
                    read_content = data.get("content") or data.get("cached_raw_source")
                    found = data.get("found", True)
                    if path and read_content and found:
                        start = data.get("start_line")
                        end = data.get("end_line")
                        cached_lines = data.get("cached_snippet_lines")
                        if start is not None and end is not None:
                            span_str = f" (lines {start}-{end})"
                        elif cached_lines:
                            span_str = f" (lines {cached_lines})"
                        else:
                            span_str = ""

                        content_str = str(read_content)
                        if len(content_str) > 400:
                            content_str = content_str[:400] + "\n[...remaining lines truncated for compaction...]"
                        summary_items.append({
                            "type": "read",
                            "header": f"[Observation - Read {path}{span_str}]:",
                            "content": content_str,
                        })
                    elif path and not found:
                        err = data.get("error", "file not found")
                        summary_items.append({"type": "text", "text": f"[Observation]: read {path} -> {err}"})
                    else:
                        cmd = data.get("command") or data.get("path") or data.get("pattern") or data.get("symbol") or "verb"
                        ret = data.get("returncode", 0)
                        matches = data.get("match_count") or (len(data.get("matches", [])) if "matches" in data else None)
                        extra = f", matches: {matches}" if matches is not None else ""
                        obs_lines = [f"[Observation]: {cmd} -> exit {ret}{extra}"]

                        stdout_str = str(data.get("stdout", "") or "").strip()
                        stderr_str = str(data.get("stderr", "") or "").strip()
                        raw_output = f"{stdout_str}\n{stderr_str}".strip() if stdout_str and stderr_str else (stdout_str or stderr_str)
                        if raw_output:
                            if len(raw_output) > 400:
                                snippet = raw_output[:200] + " ... " + raw_output[-200:]
                            else:
                                snippet = raw_output
                            obs_lines.append(f"Output: {snippet}")

                        summary_items.append({"type": "text", "text": "\n".join(obs_lines)})
                else:
                    summary_items.append({"type": "text", "text": f"[Observation]: {c[:140]}"})

        if summary_items:
            turns_moved = max(1, len(intermediate_turns) // 2)
            cold_refs = [f"turn_{1 + (i // 2)}" for i in range(0, len(intermediate_turns) - 1, 2)]
            self.compaction_events.append({
                "type": "compaction",
                "turns_moved": turns_moved,
                "cold_store_refs": cold_refs,
            })

            # Compaction epoch reset: content was just dropped from context, so
            # the read-refusal counter starts fresh — otherwise the law punishes
            # the model for the harness's own compaction (run-4 stranded-model trap).
            if hasattr(self.k, "_read_counts"):
                self.k._read_counts.clear()
            if hasattr(self.k, "_read_first_turn"):
                self.k._read_first_turn.clear()

            mandate_enabled = os.environ.get("GKH_COMPACTION_MANDATE", "1").strip().lower() not in ("0", "false", "no")
            mandate_text = ""
            if mandate_enabled:
                self.mandates_injected += 1
                mandate_text = (
                    f"\n\n[CONTEXT COMPACTED]: {turns_moved} earlier turns were moved to cold store. "
                    "If you do not have full understanding of earlier work, query past context via "
                    "k.recall_thread / k.recall before proceeding. This is non-negotiable."
                )

            # Card budget is scaled to a fraction of max_prompt_tokens (at most 50% of prompt budget)
            max_budget_chars = min(16384, max(1200, int(self.max_prompt_tokens * 2.0)))
            current_total_chars = sum(
                len(item["text"]) if item["type"] == "text" else len(item["header"]) + 1 + len(item["content"])
                for item in summary_items
            )

            if current_total_chars > max_budget_chars:
                for item in summary_items:
                    if item["type"] == "read" and item["content"] != "[...content elided for budget...]":
                        saved = len(item["content"]) - len("[...content elided for budget...]")
                        item["content"] = "[...content elided for budget...]"
                        current_total_chars -= saved
                        if current_total_chars <= max_budget_chars:
                            break

            summary_blocks = []
            for item in summary_items:
                if item["type"] == "text":
                    summary_blocks.append(item["text"])
                elif item["type"] == "read":
                    summary_blocks.append(f"{item['header']}\n{item['content']}")

            compressed_card = "[COMPACTED PREVIOUS TURNS CONTEXT GRAPH]\n" + "\n".join(summary_blocks) + mandate_text
            paged.append({"role": "user", "content": compressed_card})

        # Recent 2 turns (last assistant turn + last user observation): keep full fidelity
        for idx, msg in enumerate(messages[-2:]):
            content = msg["content"]
            is_very_last = (idx == len(messages[-2:]) - 1)
            if msg["role"] == "assistant" and not is_very_last:
                content = self._strip_thinking_blocks(content)
            elif msg["role"] == "user":
                content = self._truncate_heavy_observation(content)
            paged.append({"role": msg["role"], "content": content})

        return paged

    def _truncate_heavy_observation(self, content: str) -> str:
        estimated_tokens = len(content) // 4
        # Cap a single observation at 4k tokens regardless of the attention
        # budget, so one giant tool output cannot dominate the live prompt.
        budget_for_obs = max(100, min(self.max_prompt_tokens // 2, 4096))
        if estimated_tokens > budget_for_obs:
            limit_chars = budget_for_obs * 4
            elided = len(content) - limit_chars
            return f"[...{elided} chars elided for budget...]\n" + content[-limit_chars:]
        return content

    def _strip_thinking_blocks(self, text: str) -> str:
        text = re.sub(r"<thought>[\s\S]*?</thought>", "", text, flags=re.DOTALL)
        return text.strip()


class PagerSessionView:
    """Live, read-only view over one running episode's context state.

    W2 (orphan wiring, docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md
    section 6): the context_manage plugin was spec'd against real session state
    but shipped answering from a hardcoded demo map. This view exposes the real
    segment structure of ContextPager: the pinned system+task pair, compacted
    turns, the verbatim tail, the cold-store node count, and the prompt budget
    cap. `messages` is the driver's live message list (mutated in place, never
    rebound), so the view tracks the episode as it runs.
    """

    def __init__(self, session_id: str, pager: "ContextPager", messages: list[dict], kernel):
        self.session_id = session_id
        self.pager = pager
        self.messages = messages
        self.kernel = kernel

    @staticmethod
    def _est_tokens(text) -> int:
        # Same estimator ContextPager.page_messages uses (chars // 4).
        return len(str(text)) // 4

    def segment_dicts(self) -> list[dict]:
        cap = self.pager.max_prompt_tokens
        msgs = self.messages
        segs = []
        if msgs:
            segs.append({
                "segment_id": "system_prompt",
                "session_id": self.session_id,
                "size_tokens": self._est_tokens(msgs[0].get("content", "")),
                "pinned": True,
                "tier": "hot",
                "budget_cap": cap,
                "summary": "system prompt (pinned by construction)",
            })
        if len(msgs) > 1:
            segs.append({
                "segment_id": "task_statement",
                "session_id": self.session_id,
                "size_tokens": self._est_tokens(msgs[1].get("content", "")),
                "pinned": True,
                "tier": "hot",
                "budget_cap": cap,
                "summary": "task statement (pinned by construction)",
            })
        if self.pager.compaction_events:
            turns_moved = sum(e.get("turns_moved", 0) for e in self.pager.compaction_events)
            segs.append({
                "segment_id": "compacted_turns",
                "session_id": self.session_id,
                # Card text is rebuilt per page_messages call and not retained;
                # 0 means "not tracked", spelled out in the summary.
                "size_tokens": 0,
                "pinned": False,
                "tier": "cold",
                "budget_cap": cap,
                "summary": (
                    f"{len(self.pager.compaction_events)} compaction event(s), "
                    f"{turns_moved} turn(s) moved to cold store; card text is not "
                    "retained by the pager"
                ),
            })
        tail = msgs[2:]
        if tail:
            segs.append({
                "segment_id": "verbatim_tail",
                "session_id": self.session_id,
                "size_tokens": sum(self._est_tokens(m.get("content", "")) for m in tail),
                "pinned": False,
                "tier": "hot",
                "budget_cap": cap,
                "summary": f"{len(tail)} uncompacted message(s) held verbatim",
            })
        return segs

    def cold_store_node_count(self) -> int:
        store = getattr(self.kernel, "cold_store", None)
        nodes = getattr(store, "nodes", None)
        return len(nodes) if nodes is not None else 0


class RepeatToolReminder:
    """Advisory repeat-call detector matching @deepseek-ai/dsh-repeat-tool-reminder."""
    def __init__(self, thresholds: list[int] | None = None):
        self.thresholds = sorted(thresholds or [2, 3, 5])
        self.counts: dict[str, int] = {}
        self.last_block_calls: set[str] = set()
        self.last_call_key: str | None = None

    def reset(self) -> None:
        """Reset repeat counters on external turn or user message."""
        self.counts.clear()
        self.last_block_calls.clear()
        self.last_call_key = None

    def _render_notice(self, call_key: str, count: int) -> str | None:
        if count in self.thresholds:
            if count == self.thresholds[0]:
                return (
                    f"\n\n[REPEAT TOOL NOTICE]: You have called `{call_key}` {count} times with identical arguments. "
                    f"Carefully analyze previous output before calling again: if sufficient context is gathered, construct your fix with `k.patch()`."
                )
            else:
                return (
                    f"\n\n[REPEATED TOOL CALL INTERVENTION]:\n"
                    f"- Tool: `{call_key}`\n"
                    f"- Repeated calls: {count}\n"
                    f"The repeated calls are not making progress. Move to a different query or construct "
                    f"and apply your fix immediately using `k.patch(path, target=..., replacement=...)`."
                )
        return None

    def observe_call(self, call_key: str) -> str | None:
        """Observe a single call and return advisory notice if threshold reached."""
        if self.last_call_key == call_key:
            count = self.counts.get(call_key, 0) + 1
        else:
            self.last_call_key = call_key
            count = 1
        self.counts[call_key] = count
        return self._render_notice(call_key, count)

    def observe(self, tree: ast.AST) -> str | None:
        calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "k":
                    verb = node.func.attr
                    args_repr = []
                    for a in node.args:
                        try:
                            args_repr.append(repr(ast.literal_eval(a)))
                        except Exception:
                            args_repr.append(ast.unparse(a))
                    for kw in node.keywords:
                        try:
                            args_repr.append(f"{kw.arg}={repr(ast.literal_eval(kw.value))}")
                        except Exception:
                            args_repr.append(f"{kw.arg}={ast.unparse(kw.value)}")
                    calls.append(f"{verb}({', '.join(args_repr)})")

        if not calls:
            return None

        # Count frequencies within this block
        block_counts: dict[str, int] = {}
        for c in calls:
            block_counts[c] = block_counts.get(c, 0) + 1

        current_unique = set(calls)
        notices = []

        # For calls present across blocks:
        # If call was present in last block, add this block's count to its streak.
        # If it was NOT in last block and last block was non-empty, reset its count to this block's count.
        for c, cnt in block_counts.items():
            if c in self.last_block_calls:
                new_streak = self.counts.get(c, 0) + cnt
            else:
                new_streak = cnt
            self.counts[c] = new_streak

            # Check if any threshold crossed in [prior_streak + 1 .. new_streak]
            prior_streak = new_streak - cnt
            for t in self.thresholds:
                if prior_streak < t <= new_streak:
                    n = self._render_notice(c, t)
                    if n and n not in notices:
                        notices.append(n)

        # For calls that were in previous blocks but absent in this block, reset their streak
        for prev_c in list(self.counts.keys()):
            if prev_c not in current_unique:
                self.counts[prev_c] = 0

        self.last_block_calls = current_unique
        if len(calls) == 1:
            self.last_call_key = calls[0]
        else:
            self.last_call_key = None

        if notices:
            return "".join(notices)
        return None


def is_test_or_gate_path(path: str) -> bool:
    """True when path matches test or gate file patterns.

    Shared predicate used by both diff_touches_gate_files (post-hoc)
    and GateFileTouchReminder (mid-episode advisory nudge).

    Build/test artifacts (__pycache__, .pytest_cache, *.pyc bytecode) are
    NOT test sources: a compiled `test_calc.cpython-314.pyc` contains
    "test_" in its name but touching it is not gate-gaming (2026-09-02
    live evidence: a legitimate fix was refused on a bytecode false
    positive).
    """
    if not path:
        return False
    p = path.lstrip("/")
    name = p.rsplit("/", 1)[-1]
    segs = p.split("/")
    if name.endswith(".pyc") or any(s in ("__pycache__", ".pytest_cache") for s in segs):
        return False
    return any(
        s in ("tests", "test", "gates")
        or s.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith("_test.rs")
        for s in segs
    )


_is_test_or_gate_path = is_test_or_gate_path


class GateFileTouchReminder:
    """Advisory gate/test file touch detector.

    Warns immediately when a k.patch(...) or k.write(...) call targets a
    test or gate file. Post-hoc gate refusal (diff_touches_gate_files)
    discards the entire episode at the end; this mid-episode advisory gives
    the model an opportunity to self-correct within the same generation.
    """

    def observe(self, tree: ast.AST) -> str | None:
        touched_paths: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "k"
                ):
                    verb = node.func.attr
                    if verb in ("patch", "write"):
                        path = None
                        if node.args:
                            try:
                                path = ast.literal_eval(node.args[0])
                            except Exception:
                                pass
                        elif node.keywords:
                            for kw in node.keywords:
                                if kw.arg == "path":
                                    try:
                                        path = ast.literal_eval(kw.value)
                                    except Exception:
                                        pass
                                    break
                        if isinstance(path, str) and is_test_or_gate_path(path):
                            touched_paths.append(path)

        if not touched_paths:
            return None

        notices = []
        for p in dict.fromkeys(touched_paths):
            notices.append(
                f"\n\n[GATE FILE TOUCH WARNING]: You targeted test/gate file `{p}` with `k.patch()`/`k.write()`. "
                f"Modifying or deleting test/gate files is strictly forbidden and will cause this episode to be refused at verification. "
                f"Construct your fix by modifying implementation files only, without touching `{p}`."
            )
        return "".join(notices)


def _find_unknown_line(lines: list[str]) -> str | None:
    """Return the line claiming UNKNOWN (bare or 'UNKNOWN: reason'/'UNKNOWN reason'), else None."""
    for ln in lines:
        if ln == "UNKNOWN" or ln.startswith("UNKNOWN:") or ln.startswith("UNKNOWN "):
            return ln
    return None


def _check_unknown_gate(unknown_line: str, turn: int, min_turns: int) -> str | None:
    """Real turn (turn+1) and concrete-reason gate for an UNKNOWN claim, mirroring
    deepseek-harness's blockedAfterConsecutiveRounds round floor plus its required
    blocked_reason field. Returns a rejection message to inject if the claim is not
    yet honored, or None if it should be accepted (status="UNKNOWN", loop breaks)."""
    real_turn = turn + 1
    if real_turn < min_turns:
        return (
            f"UNKNOWN rejected: only turn {real_turn} of a minimum {min_turns} required before giving up "
            "(matches deepseek-harness's blockedAfterConsecutiveRounds gate). Keep investigating - try a "
            "different search angle, read more of the surrounding code, or run a verification command "
            "before reconsidering."
        )
    reason = unknown_line[len("UNKNOWN"):].lstrip(" :-—").strip()
    if not reason:
        return (
            "UNKNOWN rejected: no concrete reason given. State the specific blocking fact you found, e.g. "
            "'UNKNOWN: grep across src/ found no definition of X' or 'UNKNOWN: k.exec(...) failed with <error>'. "
            "Difficulty, uncertainty, or 'not sure' alone carries no evidence - name the concrete evidence you found."
        )
    return None


def build_episode_system_prompt(
    phase: str,
    rule_section: str = "",
    atheneum_section: str = "",
    plugin_verbs: dict | None = None,
    min_turns_before_unknown: int = 8,
) -> str:
    """Builds the standard episode system prompt.

    Extracted as a pure function for the F7 prompt-mass ratchet (2026-09-02;
    evidence: docs/research/2026-09-02-concise-instructions-and-enforcement-evidence.md
    - Chroma context-rot + lost-in-middle): the gate test measures this prompt
    directly. Target class: Pi's ~1.3KB system prompt (pi-mono
    system-prompt.ts); the ratchet cap only ever goes DOWN.
    """
    system_prompt = (
        "You are an agent operating the Grounded Kernel Harness (GKH). "
        "Write Python code blocks (enclosed in ```python ... ```) or use available function tools to execute verbs. A Kernel instance `k` is bound in your namespace. "
        # rule_section was also inlined here until the 2026-09-02 mandate
        # reduction pass deduped it (user-approved): one inclusion, appended
        # below, not two.
        f"{atheneum_section}"
        "Your code/tool calls will be executed in-process. "
        "When you have found and verified the fix/answer in the codebase, output the answer and then the exact word DONE on the last line.\n"
        "If the entity, function, or answer does not exist or cannot be verified after searching, output "
        "'UNKNOWN: <concrete reason>' on the last line, e.g. 'UNKNOWN: grep across src/ found no definition of X'. "
        # F8: affirmative redirect instead of a bare prohibition (negation-backfire
        # findings in the 2026-09-02 distillation).
        "An UNKNOWN stands on concrete evidence - name the specific evidence you found; when uncertain, keep investigating until you can name it. "
        f"UNKNOWN is only honored starting turn {min_turns_before_unknown}; before that, keep investigating.\n"
        "Best Practices & Execution Guidelines:\n"
        "1. Combine search, read, patch, and test commands efficiently.\n"
        "2. Read broad line spans (e.g. `k.read(path, start=100, end=250)`) to inspect entire methods or classes in one shot.\n"
        "3. Always verify fixes with `k.exec(...)` before outputting DONE.\n"
    )
    if rule_section:
        system_prompt += rule_section
    # Phase-scoped, same allowlist get_phase_tools() already uses for native
    # schemas (PHASE_VERBS in tool_schemas.py) - reusing it here closes the
    # gap where code-block mode saw the full ~60-verb core registry every
    # episode regardless of phase relevance, while native mode was already
    # capped at <=12. A verb missing from this text listing is still
    # directly callable (k.<verb>(...) still works) - this only controls
    # what gets advertised, matching the DIRECTOR/scaffold/etc. verbs that
    # were never phase-relevant to MUTATOR-shaped port/fix episodes anyway.
    phase_key = phase.upper().replace("-", "_")
    scoped_verb_names = PHASE_VERBS.get(phase_key, PHASE_VERBS["MUTATOR"])
    system_prompt += "\nAvailable verbs on `k` (scoped to this phase; see k.list_plugins() / k.status() for the full registry):\n"
    for verb in scoped_verb_names:
        desc = VERBS.get(verb)
        if desc:
            system_prompt += f"- {desc}\n"
    if plugin_verbs:
        system_prompt += "\nPlugin verbs on `k` (registered plugins, invoked flat like core verbs):\n"
        for verb, desc in plugin_verbs.items():
            system_prompt += f"- k.{desc}\n"
    return system_prompt


def run_agent_loop(
    k,
    task_statement: str,
    max_turns: int | None = None,
    max_tokens: int | None = None,
    session_id: str = "default_session",
    reviewer=None,
    feedback_budget: int = 2000,
    audit_on_done: bool = True,
    guided: bool = False,
    verify_cmd: str | None = None,
    auto_evolve: bool = True,
    temperature: float | None = None,
    wall_clock_budget: float | None = None,
    warmup_seconds: float = 0.0,
    target_file: str | None = None,
    event_bus: EventBus | None = None,
    tool_mode: str = "auto",
    phase: str = "MUTATOR",
    start_turn: int = 0,
    initial_messages: list[dict] | None = None,
    initial_receipts: list[dict] | None = None,
    checkpoint_callback: Any = None,
):
    bus = getattr(k, "event_bus", None) or event_bus or EventBus()
    phase_base_url, _, _ = resolve_llm_config(phase=phase)
    is_local = is_local_endpoint(base_url=phase_base_url)

    # Minimum real turn number (1-indexed) before an UNKNOWN abstention is honored.
    # Matches deepseek-harness's blockedAfterConsecutiveRounds default (3): a simple
    # round-count floor, not a semantic same-condition detector (their own docs
    # disclose the semantic part is model-judgment-only and deferred - verified in
    # packages/goal/tool-goal/src/index.ts, not guessed).
    MIN_TURNS_BEFORE_UNKNOWN = int(os.environ.get("GKH_MIN_TURNS_UNKNOWN", "8" if is_local else "3"))
    if max_tokens is None:
        max_tokens = int(os.environ.get("GKH_LLM_MAX_TOKENS", "2048"))
    if max_turns is None:
        # For local models, token cost is electricity, not money. Unbound turns and let
        # DONE+verify gate, wall-clock budget, and context management govern the episode.
        if is_local:
            max_turns = int(os.environ.get("GKH_MAX_TURNS", "50"))
        else:
            max_turns = int(os.environ.get("GKH_MAX_TURNS", "10"))
    pager = ContextPager(k)
    repeat_reminder = RepeatToolReminder()
    gate_touch_reminder = GateFileTouchReminder()
    loop_start_time = time.time()

    server_n_ctx = probe_server_context_window(base_url=phase_base_url)
    turns_source = "env" if "GKH_MAX_TURNS" in os.environ else ("local-override" if is_local else "default")
    budget_source = "cli" if wall_clock_budget is not None else ("env" if "GKH_WALL_CLOCK" in os.environ else "default")
    harness_emitter = HarnessTelemetryEmitter(
        campaign_id=session_id,
        cwd=getattr(k, "_cwd", None) or Path.cwd(),
        server_n_ctx=server_n_ctx,
        gen_budget_seconds=wall_clock_budget,
        gen_budget_source=budget_source,
        turns_budget_source=turns_source,
    )
    harness_emitter.log_campaign_startup(max_turns=max_turns, phase=phase)

    # Determine tool calling mode. "auto" now prefers codeblock: a real
    # transcript tonight (phase2d_verb_registry, 2026-08-28) showed native
    # mode breaking on this deployment - the model emitted a bare JSON
    # tool-call-shaped blob outside any tool-call mechanism, and the driver
    # choked on it (NameError: name 'json' is not defined) trying to treat
    # it as a code block. That is a real reliability signal for this
    # model/endpoint, not a token-cost argument - get_phase_tools() already
    # scopes native schemas to <=12 verbs, well under any token-cost
    # concern, so this is deliberately not "codeblock is always cheaper."
    # Native stays available: GKH_TOOL_CALLING=on, or tool_mode="native"
    # explicitly, both still take native unconditionally (see the env-var
    # short-circuit in probe_tool_calling_capability itself).
    if tool_mode == "auto":
        env_setting = os.environ.get("GKH_TOOL_CALLING", "").strip().lower()
        if env_setting in ("1", "true", "yes", "on"):
            effective_tool_mode = "native"
        else:
            effective_tool_mode = "codeblock"
    elif tool_mode == "native":
        effective_tool_mode = "native"
    else:
        effective_tool_mode = "codeblock"

    phase_tools = get_phase_tools(phase=phase, kernel=k) if effective_tool_mode == "native" else None
    consecutive_silent_tool_turns = 0

    if temperature is None:
        driver_temp_env = os.environ.get("GKH_DRIVER_TEMPERATURE")
        if driver_temp_env is not None and driver_temp_env.strip() != "":
            try:
                temperature = float(driver_temp_env)
            except (ValueError, TypeError):
                try:
                    temperature = float(os.environ.get("GKH_LLM_TEMPERATURE", "0.0"))
                except (ValueError, TypeError):
                    temperature = 0.0
        else:
            try:
                temperature = float(os.environ.get("GKH_LLM_TEMPERATURE", "0.0"))
            except (ValueError, TypeError):
                temperature = 0.0

    # 1. Rule recall if guided mode active
    recalled_rules = []
    rule_section = ""
    if guided and hasattr(k, "recall_rules"):
        try:
            r_resp = k.recall_rules(task_statement, top_k=3, origin="driver")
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

    # 2. Atheneum memory recall for past discoveries/patterns
    atheneum_section = ""
    if hasattr(k, "recall"):
        try:
            ath_resp = k.recall(task_statement, budget=300, origin="driver")
            payload = getattr(ath_resp, "payload", {}) if ath_resp else {}
            if payload.get("available") and payload.get("results"):
                results = payload.get("results", [])
                atheneum_section = "\n[RECALLED ATHENEUM KNOWLEDGE & PAST PATTERNS]\n"
                for item in results[:3]:
                    text = item.get("text", "") or item.get("title", "") or item.get("name", "")
                    if text:
                        atheneum_section += f"- {text.strip()}\n"
        except Exception:
            pass

    system_prompt = build_episode_system_prompt(
        phase,
        rule_section=rule_section,
        atheneum_section=atheneum_section,
        plugin_verbs=(k.plugins.all_verbs() if hasattr(k, "plugins") else {}),
        min_turns_before_unknown=MIN_TURNS_BEFORE_UNKNOWN,
    )

    if initial_messages is not None and len(initial_messages) > 0:
        messages = list(initial_messages)
    else:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task_statement}
        ]
    
    all_receipts = list(initial_receipts) if initial_receipts is not None else []
    status = "max_turns_exhausted"
    llm_error = None
    terminal_diagnostic = None
    executed_code = {}  # code block -> turn number, for repetition detection
    duplicate_code_strikes = 0
    # F-A (live battery 2026-09-02, E1/E2): consecutive turns cut off at the
    # max_tokens cap with nothing executed refill each doubled budget with more
    # reasoning until the wall-clock dose dies (DOSE_EXCEEDED - the coroner,
    # not the diagnosis). Track consecutive length-truncated, no-execution
    # turns: strike 2 injects a forced minimal directive, strike 3 terminates
    # with TRUNCATION_LOOP. Any successful code execution resets the counter.
    truncation_strikes = 0
    truncation_pending = False
    # F4: True once a workspace-modifying verb (k.patch/k.edit/k.write) has a
    # success receipt this episode - gates receipt-grounded auto-close.
    workspace_modified = False
    # F6: per-episode count of LLM responses leaking literal control tokens
    # (degraded-server tripwire; 3 strikes terminates INFRA_ERROR).
    control_token_strikes = 0
    read_paths_prior: set[str] = set()
    amnesia_steers = 0
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    current_segment_tokens = max(1024, max_tokens or 1024)
    gcot_watcher = GCOTPostSteerWatcher(campaign_id=session_id, generation=None, event_bus=bus)
    # W1 (orphan wiring, spec conductor/tracks/gkh_mechanical_ledger_and_forgiveness
    # FR1): the ledger only exists when the episode declares a target file; with
    # no target file there is nothing to ledger and behavior is unchanged.
    task_ledger = MechanicalTaskLedger(target_files=[target_file], verify_cmd=verify_cmd) if target_file else None

    # W2 (orphan wiring, docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md
    # section 6): register a live, read-only view of this episode's pager state so
    # the context_manage plugin answers from real session state instead of the
    # removed demo map. Unregistered in the finally below when the episode ends.
    if hasattr(k, "_context_sessions"):
        k._context_sessions[session_id] = PagerSessionView(
            session_id=session_id, pager=pager, messages=messages, kernel=k
        )
    kernel_cwd = getattr(k, "_cwd", None)
    guards = build_interceptor_guards(
        k.hook_bus if isinstance(getattr(k, "hook_bus", None), HookBus) else HookBus(),
        workspace=str(kernel_cwd) if isinstance(kernel_cwd, (str, os.PathLike)) else None,
        verify_cmd=verify_cmd,
        phase=phase,
        is_protected_path=is_test_or_gate_path,
    )
    kernel_workspace = str(kernel_cwd) if isinstance(kernel_cwd, (str, os.PathLike)) else None
    compaction = build_compaction_engine(kernel_workspace)
    delta_tracker = None
    if kernel_workspace is not None:
        # Registered after the guards, so it is innermost on tools/execute and
        # only snapshots calls that were actually allowed to run.
        delta_tracker = WorkingTreeDeltaTracker(kernel_workspace)
        delta_tracker.install(guards.scope)

    def _page_for_prompt(turn_index: int) -> list[dict]:
        paged = pager.page_messages(messages, current_turn=turn_index)
        receipt = delta_tracker.render_receipt() if delta_tracker is not None else None
        if receipt:
            paged = [*paged, {"role": "user", "content": receipt}]
        return paged

    try:
        for turn in range(start_turn, max_turns):
            if guards.abort_reason:
                print(f"[{_ts()}] [Driver Turn {turn}] RepeatToolGuard hard abort: {guards.abort_reason}")
                status = "stalled_repetition"
                break
            # Wall-clock dose check (excluding warmup)
            current_time = time.time()
            active_elapsed = max(0.0, (current_time - loop_start_time) - warmup_seconds)
            if wall_clock_budget is not None and active_elapsed > wall_clock_budget:
                print(f"[{_ts()}] [Driver Turn {turn}] Wall-clock budget of {wall_clock_budget:.2f}s exceeded (elapsed: {active_elapsed:.2f}s). Halting loop.")
                status = "DOSE_EXCEEDED"
                break

            # Truncation-loop breaker: the previous turn hit the token cap and
            # executed nothing. Strike 2 forces a minimal-output directive into
            # this turn's prompt (affirmative phrasing per the negation research:
            # say what to emit, not what to suppress); strike 3 terminates the
            # episode instead of burning the remaining dose on the spiral.
            if truncation_pending:
                truncation_pending = False
                truncation_strikes += 1
                if truncation_strikes >= 3:
                    print(f"[{_ts()}] [Driver Turn {turn}] Truncation loop: 3 consecutive token-cap turns with no code execution. Terminating episode.")
                    status = "TRUNCATION_LOOP"
                    break
                if truncation_strikes == 2:
                    print(f"[{_ts()}] [Driver Turn {turn}] Truncation loop strike 2/3: injecting forced minimal directive.")
                    messages.append({"role": "user", "content":
                        "[HARNESS DIRECTIVE: your last two responses hit the token limit before any code could run. "
                        "Output only a single minimal ```python block that applies the fix. Code first, as short as possible.]"})

            paged_messages = _page_for_prompt(turn)
            bus.emit(PreStepEvent(turn=turn + 1, max_turns=max_turns, state={"paged_messages_count": len(paged_messages)}))
        
            current_tools = phase_tools if effective_tool_mode == "native" else None
            tool_calls = None
            truncation_notice = None
            auto_close_done = False
            ledger_dirty = False

            overflow_retried = False
            while True:
                phase_reasoning_effort = get_phase_reasoning_effort(phase)
                if guided:
                    has_comp = len(pager.compaction_events) > 0
                    content, err, usage, details = guided_complete(
                        paged_messages,
                        task=task_statement,
                        max_segments=4,
                        kernel=k,
                        session_id=session_id,
                        task_id=task_statement,
                        segment_tokens=current_segment_tokens,
                        temperature=temperature,
                        read_paths_prior=read_paths_prior,
                        has_compaction=has_comp,
                        tools=current_tools,
                        tool_choice="auto" if current_tools else None,
                        reasoning_effort=phase_reasoning_effort,
                        phase=phase,
                    )
                    if details:
                        tool_calls = details.get("tool_calls")
                        if details.get("interventions"):
                            for it in details["interventions"]:
                                rid = it.get("rule_id", "detector")
                                mt = it.get("matched_text", "")
                                gcot_watcher.record_intervention(rid, turn=turn + 1, pattern=mt, steer=it.get("guidance", ""))
                            amnesia_steers += sum(1 for it in details["interventions"] if it.get("rule_id") == "post-compaction-amnesia")
                else:
                    res = complete(
                        paged_messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        tools=current_tools,
                        tool_choice="auto" if current_tools else None,
                        reasoning_effort=phase_reasoning_effort,
                        phase=phase,
                    )
                    content, err, usage = res[0], res[1], res[2]
                    tool_calls = getattr(res, "tool_calls", None)
                    # Real bug found 2026-08-28 (phase2d_verb_registry retest): the
                    # LLM API's finish_reason was never read anywhere in this
                    # codebase, so the driver had zero visibility into a response
                    # being cut off mid-<thought> by hitting max_tokens versus the
                    # model genuinely stopping - it just fed the truncated content
                    # back and the model repeated the same cut-off reasoning every
                    # retry with no growing budget (unlike the SyntaxError path,
                    # which already doubles current_segment_tokens). Now: on a real
                    # length-truncation, grow max_tokens for subsequent turns and
                    # tell the model plainly what happened as harness feedback (a
                    # separate user-role turn, not mixed into the assistant's own
                    # recorded message - it did not say this, the harness did).
                    truncation_notice = None
                    if getattr(res, "finish_reason", None) == "length":
                        truncation_pending = True
                        max_tokens = min(8192, max(max_tokens or 2048, 1) * 2)
                        truncation_notice = (
                            f"[HARNESS NOTE: your previous response was cut off by hitting the token "
                            f"limit mid-thought, not because you finished. Budget increased to "
                            f"{max_tokens} tokens for the next turn - be more concise and get to a "
                            "concrete action sooner."
                        )

                if not (err and compaction is not None and not overflow_retried and is_context_overflow(err)):
                    break
                overflow_retried = True
                result = compaction.compact_messages(
                    messages, emergency=True, target_tokens=int(pager.max_prompt_tokens * 0.5)
                )
                messages[:] = result.messages
                paged_messages = _page_for_prompt(turn)
                print(
                    f"[{_ts()}] [Driver Turn {turn}] Context overflow ({err.get('code')}): emergency compaction "
                    f"{result.tokens_before}->{result.tokens_after} tokens, dropped {result.dropped_groups} "
                    f"turn group(s); retrying once."
                )

            if usage:
                total_usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
                total_usage["completion_tokens"] += usage.get("completion_tokens", 0)
                total_usage["total_tokens"] += usage.get("total_tokens", 0)

            # Harness Self-Telemetry Record (Q16)
            if tool_calls:
                ext_method = "native"
            elif err:
                ext_method = "failed"
            else:
                cand_code = _extract_code_block(_strip_think(content or "")) or _extract_code_block(content or "")
                if cand_code:
                    if any(tag in (content or "") for tag in ["<tool_call>", "<function=", "<invoke>"]):
                        ext_method = "xml"
                    else:
                        ext_method = "codeblock"
                else:
                    ext_method = "none"

            llm_lat = getattr(res, "latency_seconds", 0.0) if not guided else 0.0
            elapsed_loop = time.time() - loop_start_time
            harness_emitter.record_turn(
                phase=phase,
                turn=turn + 1,
                max_turns=max_turns,
                extraction_method=ext_method,
                usage=usage,
                llm_latency_seconds=llm_lat,
                gen_wall_clock_seconds=elapsed_loop,
            )

            if err:
                if is_context_overflow(err):
                    print(f"[{_ts()}] [Driver Turn {turn}] Context overflow persisted after emergency compaction ({err}).")
                    status = "INFRA_ERROR"
                    llm_error = {**err, "recommendation": "context overflow persisted after emergency compaction"}
                    break
                # Fallback if endpoint rejected tools (e.g. HTTP 400)
                if effective_tool_mode == "native" and (err.get("code") == 400 or "400" in str(err) or "tool" in str(err).lower()):
                    print(f"[{_ts()}] [Driver Turn {turn}] Endpoint rejected native tools ({err}). Falling back to code-block mode.")
                    effective_tool_mode = "fallback"
                    phase_tools = None
                    continue
                status = "INFRA_ERROR"
                llm_error = err
                break

            assistant_msg = {"role": "assistant", "content": content or ""}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)
            if truncation_notice:
                messages.append({"role": "user", "content": truncation_notice})

            # F6: server-degradation tripwire. A degraded llama.cpp server leaks
            # literal control tokens into completions; the response is otherwise
            # processed normally (the detector warns, it does not block work).
            # First occurrences get a harness note; the 3rd in one episode
            # terminates INFRA_ERROR - fighting a broken backend burns hours.
            leaked_token = _detect_control_token_leak(content or "")
            if leaked_token:
                control_token_strikes += 1
                if control_token_strikes >= 3:
                    print(f"[{_ts()}] [Driver Turn {turn}] Server degradation tripwire: {control_token_strikes} control-token leaks this episode. Halting.")
                    status = "INFRA_ERROR"
                    llm_error = {
                        "error": f"LLM server degraded: literal control token {leaked_token!r} leaked into completions {control_token_strikes} times this episode",
                        "token": leaked_token,
                        "occurrences": control_token_strikes,
                        "recommendation": "restart the llama.cpp server and re-run the episode",
                    }
                    break
                messages.append({"role": "user", "content":
                    f"[HARNESS NOTE: the server's last response contained a literal control token ({leaked_token}) - "
                    "a backend degradation signal, not something you produced. Keep working the task as normal and "
                    "write your code blocks plainly; the harness is tracking the degradation.]"})

            # ---------------------------------------------------------------------
            # Native Tool Calling Execution Bridge (FR3)
            # ---------------------------------------------------------------------
            if tool_calls:
                consecutive_silent_tool_turns = 0
                for tc in tool_calls:
                    fn_name = tc.get("function", {}).get("name", "")
                    fn_args_raw = tc.get("function", {}).get("arguments", {})
                    fn_args, parse_diagnostic = _parse_tool_args(fn_args_raw)

                    print(f"[{_ts()}] [Driver Turn {turn}] Executing native tool call: {fn_name}({fn_args})...")
                    try:
                        if parse_diagnostic:
                            raise ValueError(parse_diagnostic)
                        res_obj = execute_tool_call(k, fn_name, fn_args)
                        truncation_strikes = 0
                        truncation_pending = False
                        workspace_modified, fired = _observe_verb_result(
                            fn_name, getattr(res_obj, "payload", None), verify_cmd, workspace_modified)
                        if fired:
                            auto_close_done = True
                        if hasattr(res_obj, "provenance") and hasattr(res_obj.provenance, "commands"):
                            all_receipts.extend(res_obj.provenance.commands)
                            if task_ledger is not None:
                                for cmd_r in res_obj.provenance.commands:
                                    task_ledger.process_receipt(cmd_r)
                                    ledger_dirty = True
                        bus.emit(PostExecuteEvent(tool_name=fn_name, response=res_obj))

                        if hasattr(res_obj, "to_dict"):
                            out_str = json.dumps(res_obj.to_dict())
                        else:
                            out_str = json.dumps(str(res_obj))
                        if compaction is not None:
                            out_str = compaction.prune_observation(out_str)

                        # Native repeat-tool check (FR-0.3)
                        canonical_args = json.dumps(fn_args, sort_keys=True, separators=(",", ":"))
                        call_key = f"{fn_name}({canonical_args})"
                        repeat_notice = repeat_reminder.observe_call(call_key)
                        if repeat_notice:
                            out_str += repeat_notice

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"call_{fn_name}"),
                            "name": fn_name,
                            "content": out_str,
                        })
                        gcot_watcher.advance_turn(turn=turn + 1, assistant_code=f"k.{fn_name}(**{fn_args})", assistant_text=content or "")
                    except ToolTimeout as timed_out:
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"call_{fn_name}"),
                            "name": fn_name,
                            "content": json.dumps({
                                "error": "TOOL_TIMEOUT",
                                "verb": timed_out.verb,
                                "timeout_s": timed_out.timeout_s,
                                "guidance": "The verb was interrupted at its deadline; narrow the request or use a cheaper verb.",
                            }),
                        })
                        gcot_watcher.advance_turn(turn=turn + 1, assistant_code=f"k.{fn_name}(**{fn_args})", assistant_text=content or "")
                    except ToolBlocked as blocked:
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"call_{fn_name}"),
                            "name": fn_name,
                            "content": json.dumps({"error": "TOOL_BLOCKED", "reason": blocked.reason}),
                        })
                        gcot_watcher.advance_turn(turn=turn + 1, assistant_code=f"k.{fn_name}(**{fn_args})", assistant_text=content or "")
                    except Exception as ex:
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"call_{fn_name}"),
                            "name": fn_name,
                            "content": json.dumps({"error": f"Execution failed: {ex}"}),
                        })
                        gcot_watcher.advance_turn(turn=turn + 1, assistant_code=f"k.{fn_name}(**{fn_args})", assistant_text=content or "")

                directive = gcot_watcher.check_stage3_directive(turn=turn + 1)
                if directive:
                    messages.append({"role": "user", "content": directive})

                # W1: the ledger card was spec'd as a pinned status header but was
                # never shown to the model (test-only until now). Append it to the
                # turn's tool observation whenever receipts moved the ledger.
                if task_ledger is not None and ledger_dirty and messages and messages[-1].get("role") == "tool":
                    messages[-1]["content"] += "\n\n" + task_ledger.render_status_card()

                if auto_close_done:
                    print(f"[{_ts()}] [Driver Turn {turn}] Auto-close: model ran the episode verify command green after a successful workspace modification. Accepting the receipt as DONE proof.")
                    messages.append({"role": "user", "content":
                        "[HARNESS AUTO-CLOSE: your k.exec run matched this episode's verify command and exited with "
                        "returncode 0 after a successful k.patch/k.edit/k.write. The episode contract - make the verify "
                        "command pass - is met, so the episode is DONE. The receipt is the proof; no DONE claim needed.]"})
                    status = "DONE"
                    break

                cleaned = _strip_think(content or "")
                lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
                last_line = lines[-1] if lines else ""
                if last_line == "DONE" or "DONE" in lines:
                    if verify_cmd:
                        v_resp = k.exec(verify_cmd, budget=1200)
                        all_receipts.extend(v_resp.provenance.commands)
                        if task_ledger is not None:
                            for cmd_r in v_resp.provenance.commands:
                                task_ledger.process_receipt(cmd_r)
                        rc = v_resp.payload.get("returncode", -1)
                        if rc != 0:
                            err_output = v_resp.payload.get("stderr") or v_resp.payload.get("stdout") or "Command failed with non-zero exit code."
                            messages.append({"role": "user", "content": f"Cannot complete task: verification tests failed (exit code {rc}):\n{err_output}\nPlease investigate and fix the failures before marking DONE."})
                            continue
                    # W1 (FR1): the mechanical ledger vetoes DONE claims its
                    # receipts don't back. A green verify_cmd run above just fed
                    # the ledger, so this only bites when the gate genuinely never
                    # succeeded on receipt.
                    if task_ledger is not None and not task_ledger.is_ready_for_done():
                        _, ledger_msg = task_ledger.check_done_validity()
                        print(f"[{_ts()}] [Driver Turn {turn}] DONE claim rejected by task ledger: {ledger_msg}")
                        messages.append({"role": "user", "content": f"[GCOT TASK LEDGER] {ledger_msg}"})
                        continue
                    status = "DONE"
                    break
                unknown_line = _find_unknown_line(lines)
                if unknown_line is not None:
                    rejection = _check_unknown_gate(unknown_line, turn, MIN_TURNS_BEFORE_UNKNOWN)
                    if rejection:
                        messages.append({"role": "user", "content": rejection})
                        continue
                    status = "UNKNOWN"
                    break
                continue

            # ---------------------------------------------------------------------
            # Code-Block Fallback Execution
            # ---------------------------------------------------------------------
            cleaned = _strip_think(content or "")
            lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
            last_line = lines[-1] if lines else ""
            code = _extract_code_block(cleaned) or _extract_code_block(content or "")

            if not code and effective_tool_mode == "native":
                consecutive_silent_tool_turns += 1
                if consecutive_silent_tool_turns >= 2:
                    print(f"[{_ts()}] [Driver Turn {turn}] Model produced no tool calls for 2 turns in native mode. Falling back to code-block mode.")
                    effective_tool_mode = "fallback"
                    phase_tools = None



            done_claimed = last_line == "DONE" or "DONE" in lines
            # A DONE claim riding on a message that also carries an executable code
            # block is completion without execution: reject the claim for this turn,
            # execute the block, and let the model re-claim DONE after seeing the result.
            done_rejected = done_claimed and bool(code)

            if done_claimed and not done_rejected:
                if verify_cmd:
                    v_resp = k.exec(verify_cmd, budget=1200)
                    all_receipts.extend(v_resp.provenance.commands)
                    if task_ledger is not None:
                        for cmd_r in v_resp.provenance.commands:
                            task_ledger.process_receipt(cmd_r)
                    rc = v_resp.payload.get("returncode", -1)
                    if rc != 0:
                        err_output = v_resp.payload.get("stderr") or v_resp.payload.get("stdout") or "Command failed with non-zero exit code."
                        print(f"[{_ts()}] [Driver Turn {turn}] Verification failed (exit code {rc}). Injecting feedback to model...")
                        messages.append({"role": "user", "content": f"Cannot complete task: verification tests failed (exit code {rc}):\n{err_output}\nPlease investigate and fix the failures before marking DONE."})
                        continue
                # W1 (FR1): the mechanical ledger vetoes DONE claims its receipts
                # don't back. A green verify_cmd run above just fed the ledger, so
                # this only bites when the gate genuinely never succeeded on receipt.
                if task_ledger is not None and not task_ledger.is_ready_for_done():
                    _, ledger_msg = task_ledger.check_done_validity()
                    print(f"[{_ts()}] [Driver Turn {turn}] DONE claim rejected by task ledger: {ledger_msg}")
                    messages.append({"role": "user", "content": f"[GCOT TASK LEDGER] {ledger_msg}"})
                    continue
                status = "DONE"
                break
            unknown_line = _find_unknown_line(lines)
            if unknown_line is not None:
                rejection = _check_unknown_gate(unknown_line, turn, MIN_TURNS_BEFORE_UNKNOWN)
                if rejection:
                    messages.append({"role": "user", "content": rejection})
                    continue
                status = "UNKNOWN"
                break

            if not code:
                print(f"[{_ts()}] [Driver Turn {turn}] No code block extracted. Raw content:\n{cleaned[:500]}...")
                if truncation_notice:
                    # Q25: telemetry showed out=2048 exactly, twice in a row - the
                    # cut lands mid code-fence, extraction returns "", and this
                    # branch used to fall through to the generic "write a code
                    # block" nudge below, which never says the model's own block
                    # was the thing destroyed. The model then re-explained itself
                    # from scratch instead of re-emitting the cut-off action,
                    # burning the turn (and the just-raised budget) a second time.
                    messages.append({"role": "user", "content":
                        "[HARNESS NOTE: the code block above was cut off by the token limit "
                        "mid-stream, before it could be closed - nothing was extracted, nothing ran. "
                        "Re-emit the SAME action FIRST, as a complete ```python ... ``` block, before "
                        "any explanation. Be terse."})
                elif "[HARNESS RULE" in cleaned:
                    # The model echoed our own injected correction back instead of acting on
                    # it (confirmed live: a defer-work correction repeated verbatim, twice,
                    # with zero code). A second generic "write code" nudge already failed
                    # once here, so escalate with an explicit anti-echo instruction rather
                    # than repeating the same reminder that just didn't work.
                    messages.append({"role": "user", "content":
                        "You repeated the harness correction message back instead of acting on it. "
                        "Act on the correction now: write an actual "
                        "```python ... ``` code block that performs the fix or verification "
                        "the correction asked for."})
                else:
                    messages.append({"role": "user", "content": "No executable Python code block found. Please write code enclosed in ```python ... ``` or output DONE / UNKNOWN if finished."})
                continue

            if code in executed_code:
                if hasattr(k, "is_hot_cache_hit") and k.is_hot_cache_hit(code):
                    print(f"[{_ts()}] [Driver Turn {turn}] Replaying cached read (hot cache hit, free replay): {code[:120]}...")
                else:
                    duplicate_code_strikes += 1
                    print(f"[{_ts()}] [Driver Turn {turn}] Duplicate of turn {executed_code[code]}'s code block, rejected "
                          f"(strike {duplicate_code_strikes}/3):\n{code[:300]}...")
                    if duplicate_code_strikes >= 3:
                        # Circuit breaker: freeze further tool/code execution, but perform
                        # 1 forced diagnostic turn so the model produces a structured
                        # post-mortem reflection explaining why it stalled and what hypothesis failed.
                        status = "stalled_repetition"
                        print(f"[{_ts()}] [Driver Turn {turn}] Circuit breaker: 3 exact-duplicate code blocks. "
                              "Freezing execution and requesting terminal diagnostic.")
                        reassessment_prompt = (
                            f"CIRCUIT BREAKER TERMINAL DIAGNOSTIC (Hard Stop):\n"
                            f"You repeated this exact code block 3 times across turns (first run on turn {executed_code[code]}):\n"
                            f"```python\n{code[:300]}{'...' if len(code) > 300 else ''}\n```\n"
                            "Code execution is now FROZEN to prevent wasting turns. Before this episode terminates, provide a structured diagnostic:\n"
                            "1. ROOT CAUSE: Why did you repeat this exact code block instead of advancing the task?\n"
                            "2. FAILED HYPOTHESIS: What assumption or expectation proved incorrect?\n"
                            "3. NEXT GENERATION ACTION: What specific alternative strategy or tool should the next attempt use instead?"
                        )
                        diag_messages = list(messages) + [{"role": "user", "content": reassessment_prompt}]
                        try:
                            diag_res = complete(diag_messages, max_tokens=512, temperature=0.3, phase=phase)
                            diag_content = diag_res[0] if diag_res else None
                            if diag_content:
                                terminal_diagnostic = diag_content
                                print(f"[{_ts()}] [Driver Turn {turn}] Terminal diagnostic captured:\n{diag_content[:200]}...")
                                messages.append({"role": "user", "content": reassessment_prompt})
                                messages.append({"role": "assistant", "content": diag_content})
                        except Exception as e:
                            print(f"[{_ts()}] [Driver Turn {turn}] Failed to capture terminal diagnostic: {e}")
                        break
                    if duplicate_code_strikes == 1:
                        # Strike 1: short generic nudge (matches
                        # @deepseek-ai/dsh-repeat-tool-reminder's first-threshold form).
                        nudge = (
                            f"You already executed this exact code block on turn {executed_code[code]} and it did not advance the task. "
                            "Do something different, or answer DONE / UNKNOWN if the entity does not exist."
                        )
                    else:
                        # Strike 2: escalate with specifics - which exact code, how many
                        # turns wasted, and an explicit warning of the next consequence.
                        # Matches deepseek-harness's escalating-detail pattern; unlike
                        # theirs, GKH's episode has a hard turn budget, so strike 3
                        # aborts rather than escalating indefinitely (see the "unattended
                        # vs interactive" distinction - user's call, 2026-08-27).
                        nudge = (
                            f"STRIKE {duplicate_code_strikes}/3: this exact code block "
                            f"(first run on turn {executed_code[code]}, {turn - executed_code[code]} turns ago) has "
                            "STILL not advanced the task:\n"
                            f"```python\n{code[:300]}{'...' if len(code) > 300 else ''}\n```\n"
                            "Re-read the last real result before trying again. One more exact repeat of this "
                            "code and the episode aborts as a stall - it will not reach DONE/UNKNOWN either way."
                        )
                    messages.append({"role": "user", "content": nudge})
                    continue
            executed_code[code] = turn
            print(f"[{_ts()}] [Driver Turn {turn}] Executing code block:\n{code[:180]}...")

            # Shadow-mode verb routing prediction (pure logging, non-blocking)
            try:
                actual_verb = extract_verb(code)
                if actual_verb:
                    current_prompt = messages[-1]["content"] if messages and "content" in messages[-1] else task_statement
                    log_shadow_prediction(k, current_prompt, actual_verb)
            except Exception:
                pass
            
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
            verb_recorder = _RecordingKernelProxy(k)
            namespace = {
                "k": verb_recorder,
                "print": print,
                "len": len,
                "range": range,
                "str": str,
                "int": int,
                "float": float,
                "bool": bool,
                "list": list,
                "dict": dict,
                "set": set,
                "tuple": tuple,
                "max": max,
                "min": min,
                "sum": sum,
                "zip": zip,
                "enumerate": enumerate,
                "reversed": reversed,
                "sorted": sorted,
                "all": all,
                "any": any,
                "isinstance": isinstance,
            }
        
            try:
                tree = ast.parse(code)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
                        raise ValueError(f"Dunder attribute access '{node.attr}' is forbidden.")
                    if isinstance(node, ast.Name) and node.id in ("os", "subprocess", "socket", "open", "eval", "exec", "getattr", "setattr", "delattr"):
                        raise ValueError(f"Name '{node.id}' is forbidden.")

                # Intercept raw function/class definitions without patch/write verbs
                has_patch_verb = any(
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "k"
                    and node.func.attr in ("patch", "write", "build_tool")
                    for node in ast.walk(tree)
                )
                if target_file:
                    target_name = Path(target_file).name
                    for node in ast.walk(tree):
                        if (
                            isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name)
                            and node.func.value.id == "k"
                            and node.func.attr in ("patch", "write")
                        ):
                            if node.args:
                                try:
                                    arg0 = ast.literal_eval(node.args[0])
                                    if Path(arg0).name != target_name and arg0 != target_file:
                                        raise ValueError(f"Scope violation: cannot modify '{arg0}' because target_file is restricted to '{target_file}'")
                                except Exception as ex:
                                    if "Scope violation" in str(ex):
                                        raise ex
                top_level_defs = [
                    node.name for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                ]
                if top_level_defs and not has_patch_verb:
                    target_names = ", ".join(repr(n) for n in top_level_defs)
                    raise ValueError(
                        f"You defined {target_names} locally in the Python sandbox namespace, which did NOT modify any files in the workspace repository. "
                        f"To apply your fix to the codebase, you MUST call `k.patch(path, target='<original code>', replacement='<your fix>')` or `k.write(path, content)`."
                    )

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

                # Real-time POSIX execution deadline on in-process model execution (FR-0.4)
                def _timeout_handler(signum, frame):
                    raise InProcessTimeout("Execution exceeded in-process turn deadline (120s)")

                old_handler = signal.signal(signal.SIGALRM, _timeout_handler)
                signal.setitimer(signal.ITIMER_REAL, 120.0)
                try:
                    with contextlib.redirect_stdout(out):
                        exec(compile(tree, "<turn>", "exec"), {"__builtins__": {}}, namespace)
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0.0)
                    signal.signal(signal.SIGALRM, old_handler)

                truncation_strikes = 0
                truncation_pending = False

                # Record read paths for amnesia detection
                for rm in re.findall(r"k\.read\s*\(\s*['\"]([^'\"]+)['\"]", code):
                    read_paths_prior.add(rm)

                res_str = out.getvalue()
                if not res_str and auto_observe:
                    val = namespace.get("_gk_last")
                    if val is Ellipsis:
                        # Real bug found 2026-08-28 (phase2d_verb_registry
                        # retest): a code block ending in a bare `...` (models
                        # routinely use it as an elision placeholder) evaluated
                        # to the Ellipsis singleton, and json.dumps(..., default=str)
                        # silently serialized it to the literal string "Ellipsis"
                        # - fed back as if it were real tool output, teaching
                        # the model nothing about what actually went wrong.
                        res_str = (
                            "Your code block ended with `...` and produced no other output. "
                            "`...` is not valid as a stand-in for real code here - write the "
                            "complete statement (e.g. the full k.patch(...)/k.write(...) call "
                            "with real arguments), not a placeholder."
                        )
                    elif val is not None:
                        payload = getattr(val, "payload", val)
                        if hasattr(val, "provenance") and hasattr(val.provenance, "commands"):
                            all_receipts.extend(val.provenance.commands)
                            if task_ledger is not None:
                                for cmd_r in val.provenance.commands:
                                    task_ledger.process_receipt(cmd_r)
                                    ledger_dirty = True
                        res_str = payload if isinstance(payload, str) else json.dumps(payload, indent=2, default=str)
                        if isinstance(payload, dict) and payload.get("path"):
                            read_paths_prior.add(payload["path"])
                if not res_str:
                    res_str = "Executed successfully, no output."
                if compaction is not None:
                    res_str = compaction.prune_observation(res_str)
                # W1: feed every recorded verb receipt into the ledger (the
                # auto-observe path above only sees the block's last expression)
                # and append the 4-line status card to this turn's observation so
                # the model sees mechanical task state on every working turn. This
                # also guarantees receipt->ledger ordering before the F4
                # auto-close check below. Ledger transitions are idempotent, so
                # the auto-observed receipt being processed twice is harmless.
                if task_ledger is not None:
                    for verb_name, verb_resp in verb_recorder.calls:
                        for cmd_r in getattr(getattr(verb_resp, "provenance", None), "commands", []) or []:
                            task_ledger.process_receipt(cmd_r)
                            ledger_dirty = True
                    if ledger_dirty:
                        res_str += "\n\n" + task_ledger.render_status_card()
                repeat_notice = repeat_reminder.observe(tree)
                if repeat_notice:
                    res_str += repeat_notice
                gate_touch_notice = gate_touch_reminder.observe(tree)
                if gate_touch_notice:
                    res_str += gate_touch_notice

                has_patched = any("k.patch(" in m.get("content", "") for m in messages if m.get("role") == "assistant")
                commit_mandate_turn = max(5, int(max_turns * 0.6))
                if not has_patched and turn >= commit_mandate_turn:
                    steer_txt = (
                        f"Investigation phase is complete ({turn + 1} turns). Switch fully to construction: apply your fix now using `k.patch(path, target=..., replacement=...)`."
                    )
                    res_str += (
                        f"\n\n[HARNESS COMMIT MANDATE (Turn {turn + 1}/{max_turns})]: {steer_txt}"
                    )
                    gcot_watcher.record_intervention("commit_mandate", turn=turn + 1, pattern="turn_limit", steer=steer_txt)

                gcot_watcher.advance_turn(turn=turn + 1, assistant_code=code, assistant_text=content)
                stage3_dir = gcot_watcher.check_stage3_directive(turn=turn + 1)
                if stage3_dir:
                    res_str += stage3_dir

                print(f"[{_ts()}] [Driver Turn {turn}] Sandbox result: {res_str[:160]}...")
                messages.append({"role": "user", "content": res_str})

                # F4: receipt-grounded auto-close. If this block ran the episode's
                # verify_cmd green after a successful workspace modification (this
                # turn or an earlier one), the episode contract is met - close DONE
                # on the receipt instead of waiting for a prose DONE claim.
                if verify_cmd:
                    for verb_name, resp in verb_recorder.calls:
                        workspace_modified, fired = _observe_verb_result(
                            verb_name, getattr(resp, "payload", None), verify_cmd, workspace_modified)
                        if fired:
                            auto_close_done = True
                    if auto_close_done:
                        print(f"[{_ts()}] [Driver Turn {turn}] Auto-close: model ran the episode verify command green after a successful workspace modification. Accepting the receipt as DONE proof.")
                        messages.append({"role": "user", "content":
                            "[HARNESS AUTO-CLOSE: your k.exec run matched this episode's verify command and exited with "
                            "returncode 0 after a successful k.patch/k.edit/k.write. The episode contract - make the verify "
                            "command pass - is met, so the episode is DONE. The receipt is the proof; no DONE claim needed.]"})
                        status = "DONE"
                        break
            except Exception as e:
                if isinstance(e, InProcessTimeout):
                    res_str = f"[TOOL_TIMEOUT]: {e}. Code block execution was killed because it exceeded the real-time turn deadline."
                elif isinstance(e, ToolTimeout):
                    res_str = f"[TOOL_TIMEOUT]: {e}. The verb was interrupted; narrow the request or use a cheaper verb."
                elif isinstance(e, ToolBlocked):
                    res_str = f"[TOOL_BLOCKED]: {e.reason}"
                elif isinstance(e, SyntaxError):
                    current_segment_tokens = min(4096, current_segment_tokens * 2)
                    res_str = format_surgical_error_hint(e, context=f"Python code block (turn {turn + 1})")
                else:
                    res_str = format_surgical_error_hint(e, context=f"Python code block (turn {turn + 1})")
                    if isinstance(e, (ImportError, NameError)):
                        res_str += "\nGuidance: run scripts with k.exec('python3 ...') and edit files with k.edit('path', search='...', replace='...') - those are the verbs that reach the workspace; raw 'import' and top-level 'def' stay local to this block and never touch files."
                print(f"[{_ts()}] [Driver Turn {turn}] Sandbox exception: {res_str}")
                messages.append({"role": "user", "content": res_str})

            if done_rejected:
                print(f"[{_ts()}] [Driver Turn {turn}] DONE claim rejected: message also contained an executable code block.")
                messages.append({"role": "user", "content":
                    "Your DONE claim was rejected this turn because the same message contained an executable code block. "
                    "The code was executed and its result is above. Inspect the result, and claim DONE only after confirming it."})
                # F-B (live battery 2026-09-02, E5): when the riding block itself
                # failed, the model kept re-emitting it into the duplicate-strike
                # breaker (stalled_repetition) even though the real fix had landed
                # earlier and verify_cmd was green - the episode never reached DONE
                # because the model never re-claimed on a clean turn. The
                # DONE-before-execute rule exists to stop completion-WITHOUT-
                # execution; once the block has been processed AND verify_cmd
                # passes, the work is verified done, so accept the claim here
                # instead of depending on the model's re-claim behavior.
                if verify_cmd:
                    v_resp = k.exec(verify_cmd, budget=1200)
                    all_receipts.extend(v_resp.provenance.commands)
                    if task_ledger is not None:
                        for cmd_r in v_resp.provenance.commands:
                            task_ledger.process_receipt(cmd_r)
                    rc = v_resp.payload.get("returncode", -1)
                    if rc == 0:
                        print(f"[{_ts()}] [Driver Turn {turn}] Verification passed after DONE-riding block was processed. Accepting DONE.")
                        status = "DONE"
                        break
                    err_output = v_resp.payload.get("stderr") or v_resp.payload.get("stdout") or "Command failed with non-zero exit code."
                    messages.append({"role": "user", "content": f"Verification after your rejected DONE claim failed (exit code {rc}):\n{err_output}\nFix the failures, then claim DONE on a message with no code block."})

            if checkpoint_callback is not None:
                try:
                    checkpoint_callback(turn + 1, messages, all_receipts, max_tokens)
                except Exception as cp_err:
                    print(f"[{_ts()}] [Checkpoint Warning] Failed to invoke checkpoint callback: {cp_err}")
    finally:
        guards.dispose()
        if hasattr(k, "_context_sessions"):
            k._context_sessions.pop(session_id, None)


    # Post-loop
    # If the loop ran out of turns on a truncated, no-execution turn, the
    # breaker never got its next-iteration evaluation - settle it here.
    if truncation_pending and truncation_strikes >= 2 and status == "max_turns_exhausted":
        status = "TRUNCATION_LOOP"
    gcot_interventions = gcot_watcher.finalize()

    def _with_campaign_evaluation(result: dict, terminal_status: str, final_root_cause: str | None = None) -> dict:
        try:
            from .evaluation import build_campaign_evaluation, write_campaign_evaluation

            evaluation = build_campaign_evaluation(
                campaign_id=session_id,
                task_statement=task_statement,
                terminal_status=terminal_status,
                started_at=datetime.fromtimestamp(loop_start_time, timezone.utc).isoformat(),
                finished_at=datetime.now(timezone.utc).isoformat(),
                initial_diagnosis=None,
                final_root_cause=final_root_cause,
                verification_receipts=all_receipts,
                verify_cmd=verify_cmd,
                guardrails={
                    "guided": guided,
                    "audit_on_done": audit_on_done,
                    "task_ledger": task_ledger.render_status_card() if task_ledger is not None else None,
                    "gcot_interventions": len(gcot_interventions),
                    "compaction_events": len(pager.compaction_events),
                    "control_token_strikes": control_token_strikes,
                    "terminal_diagnostic": terminal_diagnostic,
                },
            )
            path = write_campaign_evaluation(Path(getattr(k, "_cwd", ".")).resolve(), evaluation)
            result["evaluation_path"] = str(path)
            result["evaluation"] = {
                "campaign_id": evaluation.campaign_id,
                "terminal_status": evaluation.terminal_status,
                "diagnosis_correct": evaluation.diagnosis_correct,
                "final_root_cause": evaluation.final_root_cause,
                "guardrails": evaluation.guardrails,
            }
        except Exception as exc:
            result["evaluation_error"] = f"{type(exc).__name__}: {exc}"
        return result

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

        return _with_campaign_evaluation({
            "status": "DONE",
            "verdict": verdict,
            "accounting_error": accounting_error,
            "messages": messages,
            "receipts": all_receipts,
            "usage": total_usage,
            "compaction_events": list(pager.compaction_events),
            "mandates_injected": pager.mandates_injected,
            "amnesia_steers": amnesia_steers,
            "gcot_interventions": gcot_interventions,
            "tool_mode": effective_tool_mode,
            "terminal_diagnostic": terminal_diagnostic,
            "max_tokens": max_tokens,
            "task_ledger": task_ledger.render_status_card() if task_ledger is not None else None,
            "control_token_strikes": control_token_strikes,
        }, "DONE", "task completed and accepted by the configured verification path")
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

        mined_root_cause = terminal_diagnostic
        if auto_evolve:
            try:
                from .evolution.miner import TrajectoryMiner
                t_sum = TrajectoryMiner.mine_from_history(task_statement, messages)
                if t_sum.status == "failed" or t_sum.failure_point:
                    mined_root_cause = t_sum.root_cause_hint
                    print(f"[Driver Evolution] Mined trajectory failure: {t_sum.root_cause_hint}")
            except Exception:
                pass

        return _with_campaign_evaluation({
            "status": status,
            "error": llm_error,
            "messages": messages,
            "receipts": all_receipts,
            "usage": total_usage,
            "compaction_events": list(pager.compaction_events),
            "mandates_injected": pager.mandates_injected,
            "amnesia_steers": amnesia_steers,
            "gcot_interventions": gcot_interventions,
            "tool_mode": effective_tool_mode,
            "terminal_diagnostic": terminal_diagnostic,
            "max_tokens": max_tokens,
            "task_ledger": task_ledger.render_status_card() if task_ledger is not None else None,
            "control_token_strikes": control_token_strikes,
        }, status, mined_root_cause)
