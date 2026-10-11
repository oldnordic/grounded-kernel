"""Ephemeral working-tree delta scratchpad (gkh_dsh_parity Phase 3, FR-3.3).

``WorkingTreeDeltaTracker`` is a ``tools/execute`` listener that snapshots a
file before and after each mutating verb (patch/write/edit) and keeps, per
file, the *first seen* state as the baseline. ``summary()`` then reports the
net change since the episode began: lines added/removed, files
created/modified/deleted, and touched Python symbols. ``render_receipt()``
turns that into a deterministic receipt of at most 50 tokens, which the
driver appends to the prompt tail each turn (never into stored history, so
the KV-cache prefix is untouched).

Scope: only files changed through the mutating verbs are seen; edits made
by a shell command run via ``exec`` are not.
"""

from __future__ import annotations

import ast
import difflib
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .guards import MUTATING_VERBS, TOOLS_EXECUTE
from .hooks import PluginScope

MAX_DIFF_BYTES = 256 * 1024
RECEIPT_MAX_CHARS = 200  # 50 tokens at the harness's 4 chars/token estimate

State = str | bytes | None


@dataclass
class DeltaSummary:
    added: int = 0
    removed: int = 0
    files: dict[str, str] = field(default_factory=dict)
    symbols: list[str] = field(default_factory=list)


def _qualified_spans(tree: ast.AST) -> list[tuple[str, int, int]]:
    spans: list[tuple[str, int, int]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                first = min([child.lineno] + [d.lineno for d in child.decorator_list])
                spans.append((name, first, child.end_lineno or child.lineno))
                visit(child, f"{name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return spans


def _line_diff(old: str, new: str) -> tuple[int, int, set[int]]:
    """(added, removed, changed line numbers in ``new``, 1-based)."""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    added = removed = 0
    changed: set[int] = set()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            added += j2 - j1
            changed.update(range(j1 + 1, j2 + 1))
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag == "delete":
            changed.update({max(j1, 1), min(j1 + 1, max(len(new_lines), 1))})
    return added, removed, changed


class WorkingTreeDeltaTracker:
    def __init__(self, root: str, verbs: Iterable[str] = MUTATING_VERBS) -> None:
        self._root = os.path.realpath(root)
        self._verbs = frozenset(verbs)
        self._baseline: dict[str, State] = {}
        self._current: dict[str, State] = {}

    # -- listener ----------------------------------------------------------

    def install(self, scope: PluginScope) -> None:
        scope.on(TOOLS_EXECUTE, self._handle)

    def _resolve(self, raw: str) -> tuple[str, str] | None:
        absolute = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(self._root, raw))
        rel = os.path.relpath(absolute, self._root)
        if rel == os.pardir or rel.startswith(os.pardir + os.sep):
            return None
        return rel, absolute

    @staticmethod
    def _read_state(path: str) -> State:
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except (FileNotFoundError, IsADirectoryError):
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data

    def _handle(self, payload: dict, nxt: Callable[[Any], Any]) -> Any:
        if payload["verb"] not in self._verbs:
            return nxt(payload)
        raw = payload["args"].get("path")
        resolved = self._resolve(raw) if isinstance(raw, str) and raw else None
        if resolved is None:
            return nxt(payload)
        rel, absolute = resolved
        before = self._read_state(absolute)
        try:
            return nxt(payload)
        finally:
            self.record_change(rel, before, self._read_state(absolute))

    # -- accounting --------------------------------------------------------

    def record_change(self, rel: str, before: State, after: State) -> None:
        self._baseline.setdefault(rel, before)
        self._current[rel] = after

    def summary(self) -> DeltaSummary:
        out = DeltaSummary()
        symbols: list[str] = []
        for rel in sorted(self._current):
            base, cur = self._baseline[rel], self._current[rel]
            if base == cur:
                continue
            out.files[rel] = "A" if base is None else "D" if cur is None else "M"
            if isinstance(base, bytes) or isinstance(cur, bytes):
                continue
            old_text, new_text = base or "", cur or ""
            if len(old_text) > MAX_DIFF_BYTES or len(new_text) > MAX_DIFF_BYTES:
                continue
            added, removed, changed = _line_diff(old_text, new_text)
            out.added += added
            out.removed += removed
            if rel.endswith(".py"):
                symbols.extend(self._symbols(rel, old_text, new_text, changed))
        out.symbols = symbols
        return out

    @staticmethod
    def _symbols(rel: str, old_text: str, new_text: str, changed: set[int]) -> list[str]:
        try:
            new_spans = _qualified_spans(ast.parse(new_text)) if new_text else []
            old_spans = _qualified_spans(ast.parse(old_text)) if old_text else []
        except SyntaxError:
            return []
        touched: set[str] = set()
        for line in changed:
            containing = [s for s in new_spans if s[1] <= line <= s[2]]
            if containing:
                innermost = min(containing, key=lambda s: s[2] - s[1])
                touched.add(f"{rel}::{innermost[0]}")
        new_names = {s[0] for s in new_spans}
        removed = {f"-{rel}::{s[0]}" for s in old_spans if s[0] not in new_names}
        return sorted(touched) + sorted(removed)

    def render_receipt(self) -> str | None:
        delta = self.summary()
        if not delta.files:
            return None
        text = f"[WORKTREE Δ] +{delta.added}/-{delta.removed} {len(delta.files)}f"
        text = _bounded_join(text, " | ", [f"{status} {_short(path)}" for path, status in delta.files.items()])
        if delta.symbols and len(text) < RECEIPT_MAX_CHARS - 20:
            text = _bounded_join(text, " | sym ", [_short(s, 36) for s in delta.symbols])
        return text


def _bounded_join(current: str, prefix: str, items: list[str]) -> str:
    """Append ``prefix + items`` to ``current`` without exceeding RECEIPT_MAX_CHARS,
    ending with ``+N more`` when items are omitted."""
    shown: list[str] = []
    for index, item in enumerate(items):
        remaining = len(items) - index - 1
        tail = f" +{remaining} more" if remaining else ""
        if len(current) + len(prefix) + len(", ".join(shown + [item])) + len(tail) > RECEIPT_MAX_CHARS:
            break
        shown.append(item)
    omitted = len(items) - len(shown)
    if not shown:
        return f"{current} +{omitted} more"
    return f"{current}{prefix}{', '.join(shown)}" + (f" +{omitted} more" if omitted else "")



def _short(value: str, limit: int = 32) -> str:
    return value if len(value) <= limit else "…" + value[-(limit - 1):]
