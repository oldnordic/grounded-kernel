"""Typed lifecycle event seams for Grounded Kernel Harness.

Enables non-intrusive interception, GCOT invariant enforcement,
and telemetry streaming across agent turns and tool dispatches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Type, TypeVar

from .responses import Response

T = TypeVar("T")


@dataclass(frozen=True)
class PreStepEvent:
    """Emitted immediately before an agent turn step begins."""
    turn: int
    max_turns: int
    state: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PreExecuteEvent:
    """Emitted before a tool/verb execution begins."""
    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)
    target_file: str | None = None


@dataclass(frozen=True)
class PostExecuteEvent:
    """Emitted after a tool/verb execution completes."""
    tool_name: str
    response: Response


@dataclass(frozen=True)
class PostVerifyEvent:
    """Emitted after a generation verification gate runs."""
    task_id: str
    passed: bool
    test_output: str
    fitness_score: float = 0.0


@dataclass(frozen=True)
class RecallEvent:
    """Emitted when recall, recall_rules, recall_thread, or typed recall routes execute."""
    verb: str
    response: Response
    tokens_injected: int = 0
    topic_or_statement: str = ""
    origin: str = "model"     # "driver" or "model"
    status: str = "injected"  # "fired", "returned_nothing", "injected"
    route: str = "search+thread"  # "tasks", "wiki", "recent", "fact", "navigate", "rules", "thread", "search+thread"


@dataclass(frozen=True)
class GCOTInterventionEvent:
    """Emitted when any GCOT detector or harness intervention triggers."""
    detector_name: str
    turn: int
    matched_pattern: str = ""
    steer_text: str = ""
    campaign_id: str | None = None
    generation: int | None = None
    outcome: str = "pending"  # "effective", "ignored", "exhausted", "pending"


class EventBus:
    """Central typed publish-subscribe bus for harness lifecycle events."""

    def __init__(self) -> None:
        self._subscribers: dict[Type, list[Callable[[Any], None]]] = {}

    def subscribe(self, event_type: Type[T], handler: Callable[[T], None]) -> Callable[[], None]:
        """Subscribe a handler to an event type. Returns an unsubscribe callable."""
        self._subscribers.setdefault(event_type, []).append(handler)

        def unsubscribe() -> None:
            if event_type in self._subscribers and handler in self._subscribers[event_type]:
                self._subscribers[event_type].remove(handler)

        return unsubscribe

    def emit(self, event: Any) -> None:
        """Emit an event instance to all registered handlers for its type."""
        handlers = self._subscribers.get(type(event), [])
        for handler in list(handlers):
            try:
                handler(event)
            except Exception:
                pass
