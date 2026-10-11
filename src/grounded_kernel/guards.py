"""Interceptor guards for the ``tools/execute`` waterfall (gkh_dsh_parity Phase 2).

Each guard is a plugin: ``install(scope)`` registers its listener on the
scope's bus so ``PluginScope.dispose()`` removes it. ``build_interceptor_guards``
assembles the production set for one agent episode.

* ``RepeatToolGuard`` - vetoes consecutive identical calls and can raise an
  abort flag the driver polls (unattended evolve runs).
* ``TimeoutPolicyGuard`` - per-verb real-time deadlines via ``ITIMER_REAL``;
  an overrun surfaces as ``ToolTimeout`` (rendered as ``TOOL_TIMEOUT``).
* ``GateTouchGuard`` - vetoes mutating verbs aimed at test/gate/oracle files
  before they execute.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, Mapping

from .hooks import Block, HookBus, PluginScope

TOOLS_EXECUTE = "tools/execute"

DEFAULT_REPEAT_BLOCK_AFTER = 6
DEFAULT_EVOLVE_REPEAT_ABORT_AFTER = 12
DEFAULT_TIMEOUT_POLICY: dict[str, float] = {
    "read": 120.0,
    "search": 300.0,
    "patch": 120.0,
    "write": 120.0,
    "edit": 120.0,
    "*": 1800.0,
}
MUTATING_VERBS = ("patch", "write", "edit")


class ToolTimeout(Exception):
    """A verb exceeded its per-verb deadline and was interrupted."""

    def __init__(self, verb: str, timeout_s: float) -> None:
        super().__init__(f"Tool '{verb}' exceeded its {timeout_s}s deadline")
        self.verb = verb
        self.timeout_s = timeout_s


class _DeadlineSignal(BaseException):
    """Raised from the SIGALRM handler. BaseException so verb code using
    ``except Exception`` cannot swallow the interruption; converted to
    ``ToolTimeout`` at the guard boundary."""


class RepeatToolGuard:
    """Veto consecutive identical ``(verb, args)`` calls.

    Calls 1..block_after-1 proceed; from ``block_after`` on, each identical
    call is blocked (and still counted). With ``abort_after`` set, reaching
    that count also sets ``abort_reason`` for the driver to end the episode.
    """

    def __init__(self, block_after: int = DEFAULT_REPEAT_BLOCK_AFTER, abort_after: int | None = None) -> None:
        if block_after < 2:
            raise ValueError("block_after must be >= 2")
        if abort_after is not None and abort_after <= block_after:
            raise ValueError("abort_after must be greater than block_after")
        self.block_after = block_after
        self.abort_after = abort_after
        self.abort_reason: str | None = None
        self._last_key: str | None = None
        self._count = 0

    def install(self, scope: PluginScope) -> None:
        scope.on(TOOLS_EXECUTE, self._handle)

    def _handle(self, payload: dict, nxt: Callable[[Any], Any]) -> Any:
        verb = payload["verb"]
        key = f"{verb}:{json.dumps(payload['args'], sort_keys=True, separators=(',', ':'), default=repr)}"
        if key == self._last_key:
            self._count += 1
        else:
            self._last_key = key
            self._count = 1
        if self.abort_after is not None and self._count >= self.abort_after:
            self.abort_reason = (
                f"`{verb}` called {self._count} consecutive times with identical arguments; "
                "unattended run aborted"
            )
            return Block(self.abort_reason)
        if self._count >= self.block_after:
            return Block(
                f"`{verb}` called {self._count} consecutive times with identical arguments. "
                "Repeating it cannot make progress - change the arguments, use a different tool, "
                "or apply your fix."
            )
        return nxt(payload)


@contextmanager
def _deadline(seconds: float) -> Iterator[None]:
    """Arm ITIMER_REAL for ``seconds``; restore any outer handler/timer on exit."""

    def on_alarm(signum: int, frame: Any) -> None:
        raise _DeadlineSignal()

    old_handler = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, old_handler)


class TimeoutPolicyGuard:
    """Per-verb real-time deadlines. ``"*"`` is the fallback entry.

    Deadlines use SIGALRM, so they are only enforceable on the main thread;
    elsewhere calls run unbounded and are counted in ``unenforced_calls``.
    If an outer deadline (e.g. the code-block turn timer) would fire sooner
    than this verb's deadline, the outer one is left in charge. When this
    guard arms its own deadline it replaces any armed outer timer for the
    duration of the call, then restores the outer timer minus elapsed time.
    """

    def __init__(self, policy: Mapping[str, float]) -> None:
        if not policy:
            raise ValueError("timeout policy must not be empty")
        for verb, seconds in policy.items():
            if not seconds or seconds <= 0:
                raise ValueError(f"timeout for {verb!r} must be > 0, got {seconds!r}")
        self.policy = dict(policy)
        self.unenforced_calls = 0

    def install(self, scope: PluginScope) -> None:
        scope.on(TOOLS_EXECUTE, self._handle)

    def timeout_for(self, verb: str) -> float | None:
        return self.policy.get(verb, self.policy.get("*"))

    def _handle(self, payload: dict, nxt: Callable[[Any], Any]) -> Any:
        verb = payload["verb"]
        seconds = self.timeout_for(verb)
        if seconds is None:
            return nxt(payload)
        if threading.current_thread() is not threading.main_thread():
            self.unenforced_calls += 1
            return nxt(payload)
        outer_remaining, outer_interval = signal.getitimer(signal.ITIMER_REAL)
        if 0.0 < outer_remaining <= seconds:
            return nxt(payload)
        started = time.monotonic()
        try:
            with _deadline(seconds):
                return nxt(payload)
        except _DeadlineSignal:
            raise ToolTimeout(verb, seconds) from None
        finally:
            if outer_remaining > 0.0:
                elapsed = time.monotonic() - started
                signal.setitimer(signal.ITIMER_REAL, max(outer_remaining - elapsed, 0.001), outer_interval)


class GateTouchGuard:
    """Veto mutating verbs aimed at protected (test/gate/oracle) files."""

    def __init__(
        self,
        is_protected: Callable[[str], bool],
        *,
        root: str | None = None,
        protected_tokens: Iterable[str] = (),
        verbs: Iterable[str] = MUTATING_VERBS,
    ) -> None:
        self._is_protected = is_protected
        self._root = os.path.normpath(root) if root else None
        self._tokens = frozenset(protected_tokens)
        self._verbs = frozenset(verbs)

    def install(self, scope: PluginScope) -> None:
        scope.on(TOOLS_EXECUTE, self._handle)

    def _relative(self, path: str) -> str:
        normalized = os.path.normpath(path)
        if self._root and os.path.isabs(normalized):
            rel = os.path.relpath(normalized, self._root)
            if not rel.startswith(os.pardir):
                return rel
        return normalized

    def _handle(self, payload: dict, nxt: Callable[[Any], Any]) -> Any:
        if payload["verb"] not in self._verbs:
            return nxt(payload)
        raw = payload["args"].get("path")
        if not isinstance(raw, str) or not raw:
            return nxt(payload)
        rel = self._relative(raw)
        name = rel.rsplit("/", 1)[-1]
        if self._is_protected(rel) or rel in self._tokens or name in self._tokens:
            return Block(
                f"`{rel}` is a protected test/gate file; `{payload['verb']}` on it is forbidden "
                "(modifying the gate makes a pass meaningless). Change implementation files instead."
            )
        return nxt(payload)


def parse_timeout_policy(spec: str) -> dict[str, float] | None:
    """Parse ``"read=30,exec=900,*=1800"``. ``off``/``none`` disables (returns None)."""
    spec = spec.strip()
    if spec.lower() in ("off", "none", "0"):
        return None
    policy: dict[str, float] = {}
    for item in spec.split(","):
        verb, sep, value = item.partition("=")
        if not sep or not verb.strip():
            raise ValueError(f"invalid GKH_TOOL_TIMEOUT_POLICY entry {item!r}; expected verb=seconds")
        policy[verb.strip()] = float(value)
    return policy


class InterceptorGuards:
    """The guards installed for one agent episode, plus their scope."""

    def __init__(self, scope: PluginScope, repeat: RepeatToolGuard | None) -> None:
        self.scope = scope
        self.repeat = repeat

    @property
    def abort_reason(self) -> str | None:
        return self.repeat.abort_reason if self.repeat is not None else None

    def dispose(self) -> None:
        self.scope.dispose()


def build_interceptor_guards(
    bus: HookBus,
    *,
    workspace: str | None,
    verify_cmd: str | None,
    phase: str,
    is_protected_path: Callable[[str], bool],
    environ: Mapping[str, str] | None = None,
) -> InterceptorGuards:
    """Install the production guard set on ``bus`` and return its handle.

    * RepeatToolGuard - always. block_after=GKH_REPEAT_BLOCK_AFTER (default 6);
      abort_after=GKH_REPEAT_ABORT_AFTER, defaulting to 12 for the unattended
      EVOLVE_WORKER phase and off otherwise.
    * TimeoutPolicyGuard - always, DEFAULT_TIMEOUT_POLICY unless
      GKH_TOOL_TIMEOUT_POLICY overrides it (``off`` disables).
    * GateTouchGuard - when verify_cmd is set or phase is EVOLVE_WORKER (the
      episodes whose diffs are gate-audited); GKH_GATE_GUARD=0/1 forces it.
    """
    env = os.environ if environ is None else environ
    scope = PluginScope(bus)

    block_after = int(env.get("GKH_REPEAT_BLOCK_AFTER", DEFAULT_REPEAT_BLOCK_AFTER))
    abort_env = env.get("GKH_REPEAT_ABORT_AFTER")
    if abort_env is not None:
        abort_after: int | None = int(abort_env)
    elif phase == "EVOLVE_WORKER":
        abort_after = max(DEFAULT_EVOLVE_REPEAT_ABORT_AFTER, block_after + 1)
    else:
        abort_after = None
    repeat = RepeatToolGuard(block_after=block_after, abort_after=abort_after)

    gate_flag = env.get("GKH_GATE_GUARD")
    gate_enabled = (gate_flag == "1") if gate_flag in ("0", "1") else bool(verify_cmd) or phase == "EVOLVE_WORKER"

    # Registration order == waterfall order: gate veto first (cheapest, no
    # state), then repeat accounting, then the deadline around the verb itself.
    try:
        if gate_enabled:
            try:
                tokens = shlex.split(verify_cmd or "")
            except ValueError:
                tokens = []
            GateTouchGuard(is_protected_path, root=workspace, protected_tokens=tokens).install(scope)
        repeat.install(scope)
        policy_spec = env.get("GKH_TOOL_TIMEOUT_POLICY")
        policy = DEFAULT_TIMEOUT_POLICY if policy_spec is None else parse_timeout_policy(policy_spec)
        if policy is not None:
            TimeoutPolicyGuard(policy).install(scope)
    except BaseException:
        scope.dispose()
        raise
    return InterceptorGuards(scope, repeat)
