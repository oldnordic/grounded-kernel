"""Model-free context compaction with reversible disk caching (gkh_dsh_parity Phase 3).

* ``CCRStore`` - content-addressed disk cache (``.gkh/cache/ccr/<sha256>.txt``).
  Anything the harness removes from the prompt is first written here, so
  pruning is reversible: the model gets the exact original lines back through
  the existing ``k.read(path, start, end)`` verb (no new tool schema).
* ``CompactionEngine`` - prunes oversized tool output deterministically
  (head + tail + error/exit lines; no LLM involved) and, under context
  pressure, drops whole oldest turn groups so ``(tool_call, tool_result)``
  pairs always stay balanced.
* ``is_context_overflow`` - recognises a server-side "context exceeded" error.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CCR_REL_DIR = ".gkh/cache/ccr"
DEFAULT_THRESHOLD_TOKENS = 2000
EMERGENCY_THRESHOLD_TOKENS = 256
DEFAULT_CCR_MAX_BYTES = 256 * 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_LINE_CAP = 500
# JSON fields that carry raw command output. Source text (`content` of a read)
# is deliberately NOT here: the model asked for it, and k.read has its own span
# discipline.
_OUTPUT_FIELDS = ("stdout", "stderr", "output")
_KEEP_RE = re.compile(
    r"(?i)\b(error|failed|failure|fatal|panic(?:ked)?|traceback|exception|assert(?:ion)?)\b"
    r"|exit(?:ed)?\s+(?:code|status)|returncode"
)
_OVERFLOW_RE = re.compile(
    r"exceed_context_size|exceeds the available context|context length|context window|"
    r"context_length_exceeded|maximum context|prompt is too long|too many tokens|n_ctx|context size",
    re.IGNORECASE,
)


def estimate_tokens(text: Any) -> int:
    """Same 4-chars-per-token estimate the ContextPager uses."""
    return len(str(text)) // 4


def is_context_overflow(err: Any) -> bool:
    """True for an HTTP error that means the prompt did not fit the server's context."""
    if not isinstance(err, dict):
        return False
    code = err.get("code")
    if code == 413:
        return True
    if code != 400:
        return False
    body = " ".join(str(err.get(key) or "") for key in ("body_snippet", "reason", "details"))
    return bool(_OVERFLOW_RE.search(body))


class CCRIntegrityError(Exception):
    """A cached entry no longer hashes to its filename."""


@dataclass(frozen=True)
class CCRReceipt:
    sha256: str
    path: Path
    lines: int
    bytes: int


def _line_count(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def _split_lines(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


class CCRStore:
    """Content-addressed, integrity-checked, size-capped disk cache."""

    def __init__(self, root: str | Path, max_bytes: int | None = None) -> None:
        self.root = Path(root)
        if max_bytes is None:
            env_mb = os.environ.get("GKH_CCR_MAX_MB")
            max_bytes = int(float(env_mb) * 1024 * 1024) if env_mb else DEFAULT_CCR_MAX_BYTES
        self.max_bytes = max_bytes

    def _path(self, sha: str) -> Path:
        if not isinstance(sha, str) or not _SHA_RE.match(sha):
            raise ValueError(f"invalid CCR sha256: {sha!r}")
        return self.root / f"{sha}.txt"

    def put(self, text: str) -> CCRReceipt:
        data = text.encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        path = self._path(sha)
        self.root.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size == len(data):
            os.utime(path, None)
        else:
            tmp = path.with_suffix(f".tmp{os.getpid()}")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        self._evict(keep=path)
        return CCRReceipt(sha256=sha, path=path, lines=_line_count(text), bytes=len(data))

    def get(self, sha: str) -> str:
        path = self._path(sha)
        if not path.exists():
            raise KeyError(sha)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise CCRIntegrityError(f"CCR entry {sha} does not match its content hash")
        return data.decode("utf-8")

    def slice(self, sha: str, start: int, end: int | None = None) -> str:
        """Lines ``start..end`` (1-based, inclusive) of the cached original."""
        lines = _split_lines(self.get(sha))
        stop = len(lines) if end is None else end
        return "\n".join(lines[max(start, 1) - 1 : stop])

    def _evict(self, keep: Path) -> None:
        if not self.max_bytes:
            return
        entries = []
        for path in self.root.glob("*.txt"):
            stat = path.stat()
            entries.append((stat.st_mtime, path, stat.st_size))
        total = sum(size for _, _, size in entries)
        for _, path, size in sorted(entries, key=lambda e: e[0]):
            if total <= self.max_bytes:
                break
            if path == keep:
                continue
            path.unlink(missing_ok=True)
            total -= size


@dataclass
class CompactionResult:
    messages: list[dict]
    tokens_before: int = 0
    tokens_after: int = 0
    dropped_groups: int = 0
    dropped_messages: int = 0
    ccr_sha256: str | None = None


def _message_tokens(message: dict) -> int:
    tokens = estimate_tokens(message.get("content") or "")
    if message.get("tool_calls"):
        tokens += estimate_tokens(json.dumps(message["tool_calls"]))
    return tokens


def assert_balanced(messages: list[dict]) -> None:
    """Every assistant tool_call has exactly one later tool result, and vice versa."""
    pending: set[str] = set()
    for index, message in enumerate(messages):
        role = message.get("role")
        if role == "assistant":
            for call in message.get("tool_calls") or []:
                call_id = call.get("id")
                if call_id in pending:
                    raise ValueError(f"duplicate tool_call id {call_id!r} at message {index}")
                pending.add(call_id)
        elif role == "tool":
            call_id = message.get("tool_call_id")
            if call_id not in pending:
                raise ValueError(f"tool result {call_id!r} at message {index} has no preceding tool_call")
            pending.discard(call_id)
    if pending:
        raise ValueError(f"tool_calls without results: {sorted(pending)}")


@dataclass
class CompactionEngine:
    """Deterministic, model-free pruning plus reversible drop of old turn groups."""

    store: CCRStore
    threshold_tokens: int = DEFAULT_THRESHOLD_TOKENS
    emergency_threshold_tokens: int = EMERGENCY_THRESHOLD_TOKENS
    events: list[dict] = field(default_factory=list)

    # -- single observation ------------------------------------------------

    def prune_observation(self, content: str, *, threshold_tokens: int | None = None) -> str:
        """Prune one tool observation; returns it unchanged when under threshold."""
        threshold = self.threshold_tokens if threshold_tokens is None else threshold_tokens
        if not isinstance(content, str) or threshold <= 0 or estimate_tokens(content) <= threshold:
            return content
        try:
            data = json.loads(content)
        except (json.JSONDecodeError, ValueError):
            data = None
        if isinstance(data, (dict, list)):
            if self._prune_json(data, threshold):
                return json.dumps(data)
            return content
        return self._prune_text(content, threshold)

    def _prune_json(self, node: Any, threshold: int) -> bool:
        changed = False
        if isinstance(node, dict):
            for key, value in list(node.items()):
                if key in _OUTPUT_FIELDS and isinstance(value, str) and estimate_tokens(value) > threshold:
                    node[key] = self._prune_text(value, threshold)
                    changed = True
                elif isinstance(value, (dict, list)):
                    changed = self._prune_json(value, threshold) or changed
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    changed = self._prune_json(item, threshold) or changed
        return changed

    @staticmethod
    def _clip(line: str) -> str:
        if len(line) <= _LINE_CAP:
            return line
        cut = len(line) - 450
        return f"{line[:300]}…[{cut} chars cut]…{line[-150:]}"

    def _prune_text(self, text: str, threshold: int) -> str:
        receipt = self.store.put(text)
        budget = threshold * 4
        lines = text.split("\n")

        head: list[str] = []
        used = 0
        for line in lines:
            clipped = self._clip(line)
            if head and used + len(clipped) + 1 > budget * 0.35:
                break
            head.append(clipped)
            used += len(clipped) + 1
        tail: list[str] = []
        used = 0
        for line in reversed(lines[len(head):]):
            clipped = self._clip(line)
            if tail and used + len(clipped) + 1 > budget * 0.35:
                break
            tail.append(clipped)
            used += len(clipped) + 1
        tail.reverse()
        middle = lines[len(head) : len(lines) - len(tail)]

        kept_errors: list[str] = []
        seen: set[str] = set()
        used = 0
        for line in middle:
            if not _KEEP_RE.search(line) or line in seen:
                continue
            clipped = self._clip(line)
            if used + len(clipped) + 1 > budget * 0.2:
                break
            seen.add(line)
            kept_errors.append(clipped)
            used += len(clipped) + 1

        pruned_tokens = estimate_tokens("\n".join(middle))
        parts = list(head)
        parts.append(
            f"[... {len(middle)} lines (~{pruned_tokens} tokens) pruned; "
            f"{len(kept_errors)} error/exit lines kept below ...]"
        )
        parts.extend(kept_errors)
        if tail:
            parts.append("[... tail ...]")
            parts.extend(tail)
        parts.append(
            f"[CCR sha256={receipt.sha256} lines={receipt.lines} bytes={receipt.bytes}: full original cached at "
            f"{CCR_REL_DIR}/{receipt.sha256}.txt - retrieve exact lines with k.read(path, start, end)]"
        )
        self.events.append({
            "type": "prune",
            "sha256": receipt.sha256,
            "original_tokens": estimate_tokens(text),
            "pruned_lines": len(middle),
        })
        return "\n".join(parts)

    # -- whole message list ------------------------------------------------

    def compact_messages(
        self,
        messages: list[dict],
        *,
        emergency: bool = False,
        target_tokens: int | None = None,
    ) -> CompactionResult:
        """Return a compacted copy of ``messages`` (the input is never mutated).

        Normal pass: prune oversized tool/user observations in place (same
        count, order and tool_call ids). Emergency pass: prune at the lower
        threshold, then - if ``target_tokens`` is still exceeded - replace the
        oldest whole turn groups with one card pointing at their CCR copy. The
        first two messages and the newest group are never dropped.
        """
        threshold = self.emergency_threshold_tokens if emergency else self.threshold_tokens
        tokens_before = sum(_message_tokens(m) for m in messages)
        pruned: list[dict] = []
        for index, message in enumerate(messages):
            copy = dict(message)
            content = copy.get("content")
            if index >= 2 and copy.get("role") in ("tool", "user") and isinstance(content, str):
                copy["content"] = self.prune_observation(content, threshold_tokens=threshold)
            pruned.append(copy)

        result = CompactionResult(messages=pruned, tokens_before=tokens_before)
        if emergency and target_tokens is not None and len(pruned) > 3:
            self._drop_oldest_groups(messages, pruned, target_tokens, result)
        result.tokens_after = sum(_message_tokens(m) for m in result.messages)
        return result

    def _drop_oldest_groups(
        self, originals: list[dict], pruned: list[dict], target_tokens: int, result: CompactionResult
    ) -> None:
        starts = [i for i in range(2, len(pruned)) if pruned[i].get("role") == "assistant"]
        if len(starts) < 2:
            return
        bounds = [2] + starts[1:] + [len(pruned)]
        groups = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
        card_reserve = 160
        total = sum(_message_tokens(m) for m in pruned)
        dropped = 0
        while dropped < len(groups) - 1 and total + card_reserve > target_tokens:
            lo, hi = groups[dropped]
            total -= sum(_message_tokens(m) for m in pruned[lo:hi])
            dropped += 1
        if dropped == 0:
            return
        cut = groups[dropped - 1][1]
        removed = originals[2:cut]
        receipt = self.store.put(json.dumps(removed, ensure_ascii=False))
        card = {
            "role": "user",
            "content": (
                f"[COMPACTED CONTEXT]: {dropped} earlier turn group(s) ({len(removed)} messages) were removed "
                f"under context pressure. Full originals are cached at {CCR_REL_DIR}/{receipt.sha256}.txt "
                f"(sha256 {receipt.sha256}); read it with k.read(path, start, end) only if you need them."
            ),
        }
        result.messages = pruned[:2] + [card] + pruned[cut:]
        result.dropped_groups = dropped
        result.dropped_messages = len(removed)
        result.ccr_sha256 = receipt.sha256
        self.events.append({
            "type": "emergency_drop",
            "sha256": receipt.sha256,
            "dropped_groups": dropped,
            "dropped_messages": len(removed),
        })


def build_compaction_engine(
    workspace: str | os.PathLike | None,
    environ: dict[str, str] | None = None,
) -> CompactionEngine | None:
    """Engine rooted at ``<workspace>/.gkh/cache/ccr``; None when pruning is disabled.

    ``GKH_PRUNE_TOKENS`` overrides the per-observation threshold; ``0``/``off``
    disables pruning. With no workspace there is nowhere to cache originals, and
    pruning without a reversible cache would be lossy, so no engine is built.
    """
    if workspace is None:
        return None
    env = os.environ if environ is None else environ
    raw = str(env.get("GKH_PRUNE_TOKENS", "")).strip().lower()
    if raw in ("0", "off", "false", "no"):
        return None
    threshold = DEFAULT_THRESHOLD_TOKENS
    if raw:
        try:
            threshold = int(raw)
        except ValueError:
            threshold = DEFAULT_THRESHOLD_TOKENS
        if threshold <= 0:
            return None
    return CompactionEngine(
        store=CCRStore(Path(workspace) / CCR_REL_DIR),
        threshold_tokens=threshold,
    )
