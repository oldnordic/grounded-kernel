"""Scoped waterfall HookBus and PluginScope (gkh_dsh_parity Phase 1).

A waterfall hook lets listeners observe, enrich, or veto an operation. Each
listener receives ``(payload, next)``:

* call ``next(payload)`` to continue downstream (optionally with an enriched
  payload) and observe/transform the downstream result;
* return ``Proceed()`` / ``Proceed(new_payload)`` to continue without calling
  ``next`` yourself;
* return ``Block(reason)`` to veto: downstream listeners and the terminal
  never run, and the ``Block`` is the waterfall's result.

Listeners run in registration order (first registered is outermost).
Exceptions from listeners or the terminal propagate to the caller unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import TracebackType
from typing import Any, Callable

Listener = Callable[[Any, Callable[[Any], Any]], Any]
Disposer = Callable[[], None]


@dataclass(frozen=True)
class Block:
    """Veto result: stops the waterfall and carries the reason."""

    reason: str


@dataclass(frozen=True)
class Proceed:
    """Continue the waterfall, optionally replacing the payload."""

    payload: Any = None


class HookBus:
    """Event-keyed waterfall bus."""

    def __init__(self) -> None:
        self._listeners: dict[str, list[Listener]] = {}

    def on(self, event: str, listener: Listener) -> Disposer:
        """Register a listener. Returns a disposer that unregisters it."""
        self._listeners.setdefault(event, []).append(listener)

        def unregister() -> None:
            registered = self._listeners.get(event)
            if registered is not None and listener in registered:
                registered.remove(listener)

        return unregister

    def listener_count(self, event: str) -> int:
        return len(self._listeners.get(event, ()))

    def waterfall(self, event: str, payload: Any, terminal: Callable[[Any], Any]) -> Any:
        """Run ``payload`` through the event's listeners, then ``terminal``.

        Returns the terminal's result, or a ``Block`` if any listener vetoed.
        """
        chain = list(self._listeners.get(event, ()))

        def dispatch(index: int, current: Any) -> Any:
            if index == len(chain):
                return terminal(current)
            called = False

            def nxt(next_payload: Any) -> Any:
                nonlocal called
                if called:
                    raise RuntimeError(
                        f"hook listener for {event!r} called next() more than once"
                    )
                called = True
                return dispatch(index + 1, next_payload)

            result = chain[index](current, nxt)
            if isinstance(result, Proceed):
                if called:
                    raise RuntimeError(
                        f"hook listener for {event!r} returned Proceed after calling next()"
                    )
                return nxt(current if result.payload is None else result.payload)
            return result

        return dispatch(0, payload)


class PluginScope:
    """Owns a plugin's listeners and resources; disposes them LIFO."""

    def __init__(self, bus: HookBus) -> None:
        self._bus = bus
        self._disposers: list[Disposer] = []
        self._disposed = False

    def add_disposer(self, disposer: Disposer) -> None:
        """Register a teardown callback. Runs immediately if already disposed."""
        if self._disposed:
            disposer()
            return
        self._disposers.append(disposer)

    def on(self, event: str, listener: Listener) -> None:
        """Register a bus listener whose removal is tied to this scope."""
        self.add_disposer(self._bus.on(event, listener))

    def dispose(self) -> None:
        """Run all disposers in reverse registration order, exactly once.

        Every disposer runs even if an earlier one raises; failures are raised
        together as an ``ExceptionGroup`` afterwards.
        """
        if self._disposed:
            return
        self._disposed = True
        errors: list[Exception] = []
        while self._disposers:
            disposer = self._disposers.pop()
            try:
                disposer()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup("plugin scope teardown failed", errors)

    def __enter__(self) -> "PluginScope":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.dispose()
