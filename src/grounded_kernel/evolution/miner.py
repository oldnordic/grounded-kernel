"""Trajectory Miner — Mines execution traces and failure points from ContextGraph and Session Ledgers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TrajectoryStep:
    """Single step in an agent execution trajectory."""

    turn: int
    verb: str
    code_or_args: str
    exit_code: int
    payload_summary: str
    error: str | None = None
    receipt_count: int = 0
    duration_ms: float = 0.0


@dataclass(frozen=True)
class TrajectorySummary:
    """Summary of a mined trajectory with identified failure or divergence points."""

    task: str
    steps: list[TrajectoryStep]
    status: str  # "completed", "failed", "abstained", "budget_exhausted"
    failure_point: TrajectoryStep | None = None
    root_cause_hint: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class TrajectoryMiner:
    """Mines execution trajectories from ContextGraph nodes or raw agent loop histories."""

    @staticmethod
    def mine_from_history(task: str, history: list[dict[str, Any]]) -> TrajectorySummary:
        """Parse raw agent loop conversation history into structured trajectory steps."""
        steps: list[TrajectoryStep] = []
        failure_step: TrajectoryStep | None = None
        root_cause: str | None = None
        turn_counter = 0

        for msg in history:
            role = msg.get("role", "")
            content = str(msg.get("content", ""))

            if role == "assistant":
                turn_counter += 1
                # Extract code or action snippet
                code_snippet = content[:300].strip()
                steps.append(
                    TrajectoryStep(
                        turn=turn_counter,
                        verb="execute_code",
                        code_or_args=code_snippet,
                        exit_code=0,
                        payload_summary="",
                        error=None,
                        receipt_count=1,
                    )
                )

            elif role == "user" and "Observation:" in content:
                # Associate observation with the previous assistant step
                if steps:
                    last_step = steps[-1]
                    obs_body = content.replace("Observation:", "").strip()
                    has_error = "Error" in obs_body or "Exception" in obs_body or "Traceback" in obs_body or "FAILED" in obs_body
                    exit_code = 1 if has_error else 0
                    err_msg = obs_body[:200] if has_error else None

                    updated_step = TrajectoryStep(
                        turn=last_step.turn,
                        verb=last_step.verb,
                        code_or_args=last_step.code_or_args,
                        exit_code=exit_code,
                        payload_summary=obs_body[:200],
                        error=err_msg,
                        receipt_count=last_step.receipt_count,
                    )
                    steps[-1] = updated_step

                    if has_error and failure_step is None:
                        failure_step = updated_step
                        if "SyntaxError" in obs_body:
                            root_cause = "AST parse error or unescaped thought block"
                        elif "KeyError" in obs_body or "AttributeError" in obs_body:
                            root_cause = "Missing expected symbol or attribute in payload"
                        else:
                            root_cause = f"Command or execution error: {obs_body[:100]}"

        # Determine overall status
        status = "completed"
        if failure_step is not None:
            status = "failed"
        elif any("UNKNOWN" in s.code_or_args for s in steps):
            status = "abstained"

        return TrajectorySummary(
            task=task,
            steps=steps,
            status=status,
            failure_point=failure_step,
            root_cause_hint=root_cause,
        )

    @staticmethod
    def mine_from_context_graph(task: str, graph_nodes: list[dict[str, Any]]) -> TrajectorySummary:
        """Parse ContextGraph nodes (e.g. from recall_thread) into a trajectory."""
        steps: list[TrajectoryStep] = []
        failure_step: TrajectoryStep | None = None
        root_cause: str | None = None

        for idx, node in enumerate(graph_nodes):
            verb = str(node.get("verb", "unknown"))
            payload = node.get("payload", {})
            err = None
            exit_code = 0

            if isinstance(payload, dict):
                if "error" in payload:
                    err = str(payload["error"])
                    exit_code = 1
                elif payload.get("status") == "error":
                    err = str(payload.get("message", "Error in verb execution"))
                    exit_code = 1

            receipts = node.get("receipts", [])
            for r in receipts:
                if isinstance(r, dict) and r.get("exit_code", 0) != 0:
                    exit_code = r.get("exit_code", 1)
                    err = err or f"Command receipt non-zero exit code: {exit_code}"

            step = TrajectoryStep(
                turn=idx + 1,
                verb=verb,
                code_or_args=str(node.get("args", "")),
                exit_code=exit_code,
                payload_summary=str(payload)[:200],
                error=err,
                receipt_count=len(receipts),
            )
            steps.append(step)

            if exit_code != 0 and failure_step is None:
                failure_step = step
                root_cause = f"Verb '{verb}' failed: {err}"

        status = "failed" if failure_step else "completed"
        return TrajectorySummary(
            task=task,
            steps=steps,
            status=status,
            failure_point=failure_step,
            root_cause_hint=root_cause,
        )
