"""State Invariant Predictor — Abstract execution state transition and contract verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..responses import Response


@dataclass(frozen=True)
class StateInvariant:
    """Abstract contract that an execution step must satisfy on its transition to s_{t+1}."""

    target: str
    required_exit_code: int = 0
    min_receipts: int = 1
    expected_keys: list[str] = field(default_factory=list)
    forbidden_markers: list[str] = field(
        default_factory=lambda: [
            "todo!",
            "unimplemented!",
            "#[allow(dead_code)]",
            "SyntaxError",
            "Traceback (most recent call last)",
            "panic!",
            "FAILED",
        ]
    )
    max_payload_bytes: int = 50000


@dataclass(frozen=True)
class InvariantCheckResult:
    """Outcome of verifying state invariants against a ground-truth response."""

    satisfied: bool
    divergence_score: float  # 0.0 = perfect match, 1.0 = total contract failure
    violations: list[str]
    receipts_verified: int
    target: str


class StateInvariantPredictor:
    """Evaluates whether an action taken by the model satisfies expected state invariants."""

    @staticmethod
    def verify_transition(
        response: Response | dict[str, Any],
        invariant: StateInvariant,
    ) -> InvariantCheckResult:
        """Check if the response satisfies the given state transition invariant."""
        violations: list[str] = []

        # Extract payload and receipts
        if isinstance(response, Response):
            payload = response.payload
            receipts = response.provenance.commands
        else:
            payload = response.get("payload", {})
            receipts = response.get("provenance", {}).get("commands", [])
            if not receipts and "receipts" in response:
                receipts = response.get("receipts", [])

        # 1. Check receipt count
        if len(receipts) < invariant.min_receipts:
            violations.append(
                f"Receipt count ({len(receipts)}) is below minimum required ({invariant.min_receipts})"
            )

        # 2. Check exit codes in receipts
        for r in receipts:
            exit_code = 0
            if hasattr(r, "returncode"):
                exit_code = r.returncode
            elif hasattr(r, "exit_code"):
                exit_code = r.exit_code
            elif isinstance(r, dict):
                exit_code = r.get("returncode", r.get("exit_code", 0))

            if exit_code != invariant.required_exit_code:
                violations.append(
                    f"Command receipt exit code ({exit_code}) does not match expected ({invariant.required_exit_code})"
                )

        # 3. Check expected keys in payload
        if isinstance(payload, dict):
            for key in invariant.expected_keys:
                if key not in payload:
                    violations.append(f"Payload is missing expected key: '{key}'")
        else:
            if invariant.expected_keys:
                violations.append("Payload is not a dictionary but expected keys were specified")

        # 4. Check forbidden markers in payload & receipts
        payload_str = str(payload)
        for marker in invariant.forbidden_markers:
            if marker in payload_str:
                violations.append(f"Forbidden marker detected in payload: '{marker}'")

        for r in receipts:
            r_str = str(r)
            for marker in invariant.forbidden_markers:
                if marker in r_str:
                    violations.append(f"Forbidden marker detected in command receipt: '{marker}'")

        # Compute divergence score
        total_checks = (
            1  # receipt count check
            + max(len(receipts), 1)  # exit code check
            + max(len(invariant.expected_keys), 1)  # key presence check
            + max(len(invariant.forbidden_markers), 1)  # forbidden scan check
        )
        divergence = min(1.0, len(violations) / max(1, total_checks))
        satisfied = len(violations) == 0

        return InvariantCheckResult(
            satisfied=satisfied,
            divergence_score=divergence,
            violations=violations,
            receipts_verified=len(receipts),
            target=invariant.target,
        )
