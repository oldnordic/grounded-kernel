"""Grounded Kernel Harness (GKH) v0 — the narrow waist.

The model writes Python against ~6 verbs; the kernel executes real local CLIs
(magellan, atheneum, git, cargo) via subprocess with timeouts. Verbs come
from the AGENTS.md workflows (investigate / impact / review_changes / verify /
recall / rerun), NOT from CLI flag lists. Defaults are policy: unified DB
paths, depth limits, gate order.

v0 scope (per dispatch): connect + investigate / impact / review_changes /
verify / recall / rerun / audit_deliverables + audit_security (the auditor
pair's deterministic floor). NOT in v0 (v0.2+, room left in the
architecture): LLM auditor subagents, k.learn_skill, k.record, ledger
hash-chaining.
"""

from __future__ import annotations

import ast
from collections import OrderedDict
import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import llm
from .cold_store import ColdStore
from .context_graph import ContextGraph, ContextNode, ContextEdge, Thread, ThreadStatus
from .errors import KernelError, UnknownVerbError
from .ledger import ledger_append, load_session_receipt
from .plugins import PluginManager
from .events import EventBus, PostExecuteEvent, RecallEvent
from .hooks import HookBus
from .receipts import CommandReceipt, parse_tool_json, run_command
from .responses import Response, make_response

UNIFIED_DB_ROOT = Path.home() / ".magellan"
DEFAULT_ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"
DEFAULT_MATH_BASE_URL = "http://127.0.0.1:8081"

# magellan stamps every JSON envelope with these per-run values; they differ
# on every invocation even when the underlying answer is identical.
VOLATILE_JSON_KEYS = frozenset({"execution_id", "timestamp"})

VERBS = {
    "read": "k.read(path, start=1, end=None, budget=400) — read lines from any file in workspace bounded by token budget",
    "edit": "k.edit(path, search, replace, budget=400) — forgiving search-and-replace edit with whitespace tolerance and fuzzy anchoring",
    "write": "k.write(path, content, overwrite=True, budget=400) — create or overwrite a file in workspace producing CommandReceipt",
    "patch": "k.patch(path, target, replacement, budget=400) — replace exact target text in an existing file with replacement",
    "exec": "k.exec(cmd, timeout=30, budget=400) — execute shell command in workspace producing CommandReceipt",
    "build_tool": "k.build_tool(name, code, purpose=None, budget=400) — synthesize and register a new self-contained Python tool",
    "status": "k.status(budget=400) — workspace status, git head, registered plugins and available verbs",
    "context": "k.context(symbol, budget=1500, path=None, depth=2) — priority-ranked context pack (target definition + callees + callers + tests, backed by grounded-graph)",
    "investigate": "k.investigate(symbol, budget=400, path=None) — definition + callers + callees packet (AST or index-backed)",
    "search": "k.search(pattern, budget=400) — grep-style content search over the repo; use for features/flags/strings, NOT symbol names (use investigate for those). Zero matches means the thing is absent — answer UNKNOWN.",
    "impact": "k.impact(symbol, depth=3, budget=400) — blast radius: impact + affected records",
    "navigate": "k.navigate(query, depth=2, k=8, budget=600) — looking for associative graph connections, mind-map neighborhoods and typed relation paths",
    "serve": "k.serve(prompt, system=None, max_tokens=1024, budget=400) — query the configured LLM endpoint (GKH_LLM_BASE_URL/GKH_LLM_API_KEY/GKH_LLM_MODEL env vars); honest error payload when unconfigured or unreachable",
    "guided_serve": "k.guided_serve(prompt, system=None, max_segments=8, budget=400) — query LLM with rule-guided completion (GCOT); intercepts banned reasoning patterns and steers back to compliance",
    "math": "k.math(query, budget=400) — POST query to the certified math brain (memoria math_serve, GKH_MATH_BASE_URL) for exact symbolic/algebraic answers; clean error if unreachable",
    "review_changes": "k.review_changes(repo=None, depth=2) — git diff -> changed symbols -> blast radius -> minimal read set",
    "verify": "k.verify(scope='narrow', repo=None) — run the repo's gate (cargo fmt/check/test); raw outputs in receipts",
    "recall": "k.recall(topic, budget=300, project=None) — looking for fuzzy topic search over decisions, discoveries, and history",
    "recall_lineage": "k.recall_lineage(task_id, budget=800, max_depth=3) — pull-based query over the evolution engine's lineage graph: prior attempts, related discoveries, confirmed targets for a task",
    "mistakes": "k.mistakes(task_id=None, budget=500, limit=8) — recall past policy-violation refusals (gate-gaming) specifically, distinct from legitimate failed attempts",
    "recall_tasks": "k.recall_tasks(status=None, project=None, limit=20, budget=400) — looking for pending tasks / kanban work items",
    "recall_wiki": "k.recall_wiki(topic, project=None, limit=5, budget=400) — looking for wiki documentation or concepts",
    "recall_recent": "k.recall_recent(kind='discoveries', since=None, limit=10, project=None, budget=400) — looking for recent events, discoveries, or sessions (since: '5m', '3h', '2d')",
    "recall_fact": "k.recall_fact(key, project=None, budget=400) — looking for known key-value facts in memory",
    "rerun": "k.rerun(receipt) — re-execute a recorded command and diff the result (subagent-check protocol)",
    "audit_deliverables": "k.audit_deliverables(path, claims=None, budget=1200) — deterministic floor: banned-pattern scan + cargo test re-execution + claim re-execution; PASS/FAIL/INCONCLUSIVE with receipts",
    "audit_security": "k.audit_security(path, budget=1200) — deterministic floor of the security auditor: secret scan (masked, never raw values) + dangerous-call scan + dependency-manifest deltas; PASS/FAIL/INCONCLUSIVE with receipts",
    "audit_wiring": "k.audit_wiring(entry_point=None, path='.', budget=400) — mod-declaration BFS from entry_point (default src/lib.rs + src/bin/*.rs); returns {wired, orphans, status} flagging src/**/*.rs never wired into the crate",
    "ledger_append": "k.ledger_append(session_id, kind, verdict, payload, receipts, budget=400) — append entry to the hash-chained verdict ledger",
    "ledger_verify": "k.ledger_verify(session_id, budget=400) — verify a session's hash-chained verdict ledger (PASS/FAIL/INCONCLUSIVE)",
    "learn_skill": "k.learn_skill(name, recipe, receipts, budget=400) — capture a novel command sequence as a new callable skill",
    "verify_skill": "k.verify_skill(name, budget=400) — runs the skill's recipe end-to-end against the real kernel",
    "list_skills": "k.list_skills(budget=400) — typed payload listing skills with status/confidence/last_verified",
    "get_skill": "k.get_skill(name, budget=400) — exact-name skill lookup; unaffected by list-budget truncation",
    "run_skill": "k.run_skill(name, budget=400) — runs verified skills step-by-step through the kernel",
    "audit_pair": "k.audit_pair(path, task_statement, claims=None, budget=1200) — LLM auditor pair (adversarial, evolving over floor)",
    "map_repo": "k.map_repo(path='.', budget=800) — structured onboarding map (languages, manifests, build/test layout, verify command, git state, conductor tracks)",
    "adversarial_review": "k.adversarial_review(diff, task_statement, budget=800) — diff-only assume-wrong reviewer (Bun pattern)",
    "record_review": "k.record_review(audit_id, reviewer, verdict, reasoning, budget=400) — Records an LLM auditor review",
    "record_cheat": "k.record_cheat(description, signature, evidence_receipts, budget=400) — Adds a detection signature to the library",
    "digest_failures": "k.digest_failures(digest_id, budget=400) — Digest failures from ledgers into categories",
    "propose_edits": "k.propose_edits(digest_id, budget=400) — Propose skill/harness edits from a failure digest",
    "recall_rules": "k.recall_rules(task_statement, top_k=5, budget=400) — retrieve relevant rule-graph nodes matching task statement ordered by utility desc with top_k cutoff",
    "rule_outcome": "k.rule_outcome(rule_id, helped, budget=400) — update utility of a rule node based on outcome and atomically persist to seed",
    "settle_interventions": "k.settle_interventions(task_id, verdict, budget=400) — read gcot_intervention entries tagged with task_id and call rule_outcome to update rule utility",
    "spawn": "k.spawn(task, budget=2000, max_turns=10, timeout_s=300) — fork a budgeted subagent; result accepted only after parent k.rerun re-executes every claimed receipt",
    "open_thread": "k.open_thread(thread_id, title, invariants=None, budget=400) — open a named investigation/action thread in the topological context graph",
    "close_thread": "k.close_thread(thread_id, summary, archive_db_path=None, budget=400) — close and durably archive a thread to SQLite, collapsing it to a summary edge",
    "recall_thread": "k.recall_thread(thread_id, archive_db_path=None, budget=400) — recall an archived thread from memory or SQLite disk store",
    "inspect_node": "k.inspect_node(node_id, archive_db_path=None, budget=400) — demand-page full L2 fidelity details of a specific node",
    "compile_context": "k.compile_context(max_tokens=4096, budget=400) — compile tiered context (Invariants, Active Mind-Map, Paged Working Set) within token budget",
    "list_plugins": "k.list_plugins(budget=400) — list all registered plugins with their purpose or quarantine status",
    "register_plugin": "k.register_plugin(name, module, purpose, budget=400) — dynamically register a new Python plugin module into the harness",
    "register_plugin_code": "k.register_plugin_code(name, code, purpose=None, budget=400) — validate, persist and register live Python plugin code",
    "load_persisted_plugins": "k.load_persisted_plugins(budget=400) — scan disk and Atheneum memory to load persisted plugins",
    "evolve_skill": "k.evolve_skill(name, eval_tasks=None, budget=400) — reflectively mutate and evolve a skill recipe against anti-cheat gates",
    "evolve_plugin": "k.evolve_plugin(name, eval_tasks=None, budget=400) — reflectively mutate and evolve a Python plugin against anti-cheat gates",
    "compose_plugin": "k.compose_plugin(name, workflow_spec, code=None, eval_tasks=None, budget=400) — synthesize, gate, and mount a multi-tool composite plugin",
    "dream": "k.dream(min_utility=0.20, dry_run=False, budget=400) — consolidate SQLite thread memory, prune rotted rules, and distill new invariants",
    "scaffold": "k.scaffold(name, path, lang='python', verify_cmd=None, purpose=None, budget=600) — scaffold new project",
    "git_status": "k.git_status(path='.', budget=400) — receipted git status with branch & porcelain diff state",
    "git_diff": "k.git_diff(path='.', staged=False, budget=400) — receipted git diff (working tree or staged)",
    "git_log": "k.git_log(path='.', limit=10, budget=400) — receipted git commit log (most recent N commits)",
    "git_commit": "k.git_commit(path='.', message='', files=None, budget=400) — guarded commit (scans banned patterns, gkh: prefix)",
    "ci": "k.ci(path='.', verify_cmd=None, budget=600) — runs repository gate, logs full output, returns compact digest",
}




def connect(
    project_or_db: str | None = None,
    *,
    cwd: str | None = None,
    atheneum_db: str | None = None,
    timeout: int = 60,
    gate_timeout: int = 900,
    spawn_worker_cmd: list[str] | None = None,
    remote: str | None = None,
    auth_token: str | None = None,
) -> "Kernel":
    """Resolve a project name, explicit DB path, remote endpoint, or standalone workspace directory into a Kernel."""
    if remote is not None:
        from .remote import RemoteKernelProxy
        return RemoteKernelProxy(endpoint=remote, auth_token=auth_token, timeout=float(timeout))

    cwd_str = str(cwd or os.getcwd())
    adb = Path(atheneum_db).expanduser() if atheneum_db else DEFAULT_ATHENEUM_DB

    if project_or_db is None:
        return Kernel(
            db=None,
            project=Path(cwd_str).name,
            cwd=cwd_str,
            atheneum_db=adb,
            timeout=timeout,
            gate_timeout=gate_timeout,
            spawn_worker_cmd=spawn_worker_cmd,
        )

    raw = str(project_or_db)
    candidate = Path(raw).expanduser()

    def _validate_db(path: Path) -> None:
        if not path.exists():
            return
        if path.stat().st_size == 0:
            raise KernelError(f"invalid database at {path}: file is empty (0 bytes)")
        try:
            with open(path, "rb") as f:
                header = f.read(16)
        except OSError as err:
            raise KernelError(f"invalid database at {path}: cannot read file ({err})") from err
        if header != b"SQLite format 3\x00":
            raise KernelError(f"invalid database at {path}: missing SQLite header")

    if candidate.suffix == ".db" or os.sep in raw or candidate.is_absolute():
        if not candidate.exists():
            raise KernelError(
                f"no database at {candidate}. Build one: "
                f"magellan watch --root ./src --db {candidate} --scan-initial"
            )
        _validate_db(candidate)
        db, project = candidate, candidate.stem
    else:
        db = UNIFIED_DB_ROOT / raw / f"{raw}.db"
        if not db.exists():
            available = sorted(
                p.parent.name for p in UNIFIED_DB_ROOT.glob("*/*.db")
            )
            raise KernelError(
                f"no unified code-index DB for project {raw!r} at {db}.\n"
                f"Available projects: {', '.join(available) or '(none)'}\n"
                f"Build one: magellan watch --root ./src --db {db} --scan-initial"
            )
        _validate_db(db)
        project = raw

    return Kernel(
        db=db,
        project=project,
        cwd=cwd_str,
        atheneum_db=adb,
        timeout=timeout,
        gate_timeout=gate_timeout,
        spawn_worker_cmd=spawn_worker_cmd,
    )



_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> dict:
    """git diff --unified=0 -> {path: [(start_line, end_line), ...]}.

    Ported from ~/Projects/scripts/magellan-diff (same logic, kept in-package
    so every magellan call below gets its own receipt).
    """
    files: dict[str, list] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            files.setdefault(current, [])
        elif line.startswith("+++ /dev/null"):
            current = None  # deleted file
        elif line.startswith("@@") and current is not None:
            m = _HUNK.match(line)
            if m:
                start = int(m.group(1))
                count = int(m.group(2) or "1")
                if count > 0:
                    files[current].append((start, start + count - 1))
    return {f: ranges for f, ranges in files.items() if ranges}


def _strip_volatile(node):
    if isinstance(node, dict):
        return {
            k: _strip_volatile(v)
            for k, v in node.items()
            if k not in VOLATILE_JSON_KEYS
        }
    if isinstance(node, list):
        return [_strip_volatile(v) for v in node]
    return node


def _tail(text: str, limit: int = 2000) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return f"[...{len(text) - limit} chars elided...]\n" + text[-limit:], True


def _native_ast_investigate(cwd: str, symbol: str, path: str | None = None) -> list[dict]:
    """Native Python AST and text symbol scanner when no Magellan DB is present."""
    base = Path(cwd)
    candidate_files = []
    if path:
        p = base / path if not Path(path).is_absolute() else Path(path)
        if p.is_file():
            candidate_files.append(p)
    else:
        for ext in ("py", "rs", "toml", "sh"):
            candidate_files.extend(base.rglob(f"*.{ext}"))

    matches = []
    for file_path in sorted(set(candidate_files)):
        if any(part in file_path.parts for part in (".git", ".venv", "venv", "target", "node_modules", "__pycache__", ".magellan", ".pytest_cache")):
            continue
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        try:
            rel_path = str(file_path.relative_to(base))
        except ValueError:
            rel_path = str(file_path)

        if file_path.suffix == ".py":
            try:
                tree = ast.parse(content, filename=str(file_path))
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        if node.name == symbol:
                            start_line = getattr(node, "lineno", 1)
                            end_line = getattr(node, "end_lineno", start_line)
                            kind = "class" if isinstance(node, ast.ClassDef) else "function"
                            doc = ast.get_docstring(node) or ""
                            file_lines = content.splitlines()
                            source_snippet = "\n".join(file_lines[start_line - 1:end_line])
                            if len(source_snippet) > 2500:
                                source_snippet = source_snippet[:2500] + "\n[...truncated...]"
                            matches.append({
                                "name": symbol,
                                "kind": kind,
                                "file": rel_path,
                                "lines": [start_line, end_line],
                                "doc": doc,
                                "source": source_snippet,
                            })
                    elif isinstance(node, ast.Assign):
                        for target in node.targets:
                            if isinstance(target, ast.Name) and target.id == symbol:
                                start_line = getattr(node, "lineno", 1)
                                end_line = getattr(node, "end_lineno", start_line)
                                file_lines = content.splitlines()
                                source_snippet = "\n".join(file_lines[start_line - 1:end_line])
                                matches.append({
                                    "name": symbol,
                                    "kind": "constant",
                                    "file": rel_path,
                                    "lines": [start_line, end_line],
                                    "doc": "",
                                    "source": source_snippet,
                                })
            except Exception:
                pass
        else:
            pattern = re.compile(rf"\b(fn|def|class|struct|enum|let|const)\s+{re.escape(symbol)}\b")
            for i, line in enumerate(content.splitlines(), start=1):
                if pattern.search(line) or line.strip().startswith(f"{symbol} ="):
                    matches.append({
                        "name": symbol,
                        "kind": "definition",
                        "file": rel_path,
                        "lines": [i, i],
                        "doc": "",
                    })
    return matches


class Kernel:
    """The connector. Construct via connect(), not directly."""

    def __init__(
        self,
        *,
        db: Path | None = None,
        project: str,
        cwd: str,
        atheneum_db: Path,
        timeout: int,
        gate_timeout: int,
        spawn_worker_cmd: list[str] | None = None,
    ):
        self._db = Path(db) if db is not None else None
        self._project = project
        self._cwd = str(cwd)
        self._atheneum_db = Path(atheneum_db)
        self._timeout = timeout
        self._gate_timeout = gate_timeout
        self._spawn_worker_cmd = list(spawn_worker_cmd) if spawn_worker_cmd is not None else None
        self._session_id = os.environ.get("GKH_SESSION_ID") or f"{project}-session"
        head = run_command(["git", "rev-parse", "HEAD"], self._cwd, 10)
        self._git_head = (
            head.stdout.strip() if head.returncode == 0 else None
        )
        self.context_graph = ContextGraph(session_id=self._session_id)
        self.plugins = PluginManager(self)
        self.event_bus = EventBus()
        self.hook_bus = HookBus()
        self._read_counts: dict[str, int] = {}
        self._search_counts: dict[str, int] = {}
        self._read_cache: dict[str, dict] = {}
        self._cold_store = ColdStore()
        # Live episode session views (PagerSessionView), keyed by session id.
        # run_agent_loop registers its episode at start and unregisters at end;
        # the context_manage plugin answers context_inspect/context_manage from
        # this registry, never from static demo data (W2, 2026-09-02).
        self._context_sessions: dict = {}
        self._hot_cache: OrderedDict[tuple[str, int, int | None], dict] = OrderedDict()
        self._max_hot_cache_entries = 8

    def _archive_db(self, override: str | None = None) -> str:
        """Resolve the GKH-owned thread archive DB path.

        Default is `<cwd>/.gkh/archive.db` — GKH-private archive tables must
        never live in atheneum's memory DB (daemon-held, CLI-only per repo
        policy). An explicit override is honored as-is.
        """
        if override:
            return override
        return str(Path(self._cwd) / ".gkh" / "archive.db")

    # -- introspection ----------------------------------------------------

    @property
    def db(self) -> Path | None:
        return self._db

    @property
    def project(self) -> str:
        return self._project

    @property
    def verbs(self) -> dict:
        return dict(VERBS)

    @property
    def cold_store(self) -> ColdStore:
        return self._cold_store

    @property
    def hot_cache(self) -> OrderedDict:
        return self._hot_cache

    def has_hot_cache(self, path: str, start: int = 1, end: int | None = None) -> bool:
        """Check if a path and line span is currently present in the hot cache."""
        norm_key = str(path)
        return (norm_key, int(start), int(end) if end is not None else None) in self._hot_cache

    def is_hot_cache_hit(self, code: str) -> bool:
        """Determines if the given code block is a read query that hits the hot cache."""
        code_str = code.strip()
        m = re.search(r"k\.read\(\s*['\"]([^'\"]+)['\"](?:\s*,\s*(\d+))?(?:\s*,\s*(\d+))?", code_str)
        if m:
            path = m.group(1)
            start = int(m.group(2)) if m.group(2) else 1
            end = int(m.group(3)) if m.group(3) else None
            for (c_path, c_s, c_e) in self._hot_cache:
                if c_path == path:
                    if end is None or (c_s == start and (c_e == end or c_e is None)):
                        return True
        return False

    def plugin(self, name: str, **config):
        """Get a plugin handle (lazy: manifest only until first verb call).

        k.plugins.listing() advertises one line per registered plugin;
        config (e.g. addr= for envoy) is passed to every verb via ctx.config.
        """
        return self.plugins.plugin(name, **config)

    def __getattr__(self, name: str):
        # Errors teach: unknown attributes list the valid verbs with usage.
        if name.startswith("_"):
            raise AttributeError(name)
        # Flat plugin-verb dispatch: k.calc(...) resolves the same as the
        # namespaced k.plugins.memoria.calc(...) when exactly one registered
        # plugin claims the name (see PluginManager.find_verb_owner — static
        # lookup, does not import the plugin module until actually called).
        owner = self.plugins.find_verb_owner(name)
        if owner is not None:
            return getattr(self.plugins.plugin(owner), name)
        close = difflib.get_close_matches(name, VERBS, n=1)
        hint = f" Did you mean '{close[0]}'?" if close else ""
        usage = "\n".join(f"  {line}" for line in VERBS.values())
        raise UnknownVerbError(
            f"Unknown verb {name!r}.{hint}\nValid verbs:\n{usage}"
        )

    def __repr__(self) -> str:
        return f"<Kernel project={self._project!r} db={self._db}>"

    # -- plumbing ---------------------------------------------------------

    def _dbs(self) -> dict:
        dbs = {"atheneum": str(self._atheneum_db)}
        if self._db is not None:
            dbs["magellan"] = str(self._db)
        return dbs

    def _run(self, argv: list[str], receipts: list, cwd=None, timeout=None, env=None) -> CommandReceipt:
        receipt = run_command(argv, cwd or self._cwd, timeout or self._timeout, env=env)
        receipts.append(receipt)
        return receipt

    def _magellan(self, args: list[str], receipts: list, cwd=None) -> tuple[dict | None, CommandReceipt]:
        if self._db is None or not self._db.exists():
            receipt = CommandReceipt(
                argv=["magellan", *args],
                cwd=cwd or self._cwd,
                returncode=1,
                stdout="",
                stderr=f"no magellan DB available at {self._db}",
                started_at=datetime.now(timezone.utc).isoformat(),
                duration_ms=0,
                timed_out=False,
            )
            receipts.append(receipt)
            return None, receipt
        receipt = self._run(
            ["magellan", *args, "--db", str(self._db), "--output", "json"],
            receipts,
            cwd=cwd,
        )
        return parse_tool_json(receipt.stdout), receipt

    # -- core universal verbs ----------------------------------------------

    def read(
        self,
        path: str,
        start: int | None = None,
        end: int | None = None,
        budget: int = 1200,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> Response:
        """Universal token-budgeted reading of any file in workspace."""
        if start_line is not None:
            if start is not None:
                raise TypeError("k.read() got both 'start' and 'start_line' — pass only one")
            start = start_line
        if end_line is not None:
            if end is not None:
                raise TypeError("k.read() got both 'end' and 'end_line' — pass only one")
            end = end_line
        start = 1 if start is None else start
        receipts: list = []
        target = Path(self._cwd) / path if not Path(path).is_absolute() else Path(path)
        norm_key = str(path)
        s = max(1, start)
        e = int(end) if end is not None else None
        cache_key = (norm_key, s, e)

        # Task-definition files (track specs) are exempt: re-reading the spec is
        # always legitimate — it is the work order, and compaction may drop it
        # from context at any time (run-4 stranded-model evidence).
        _spec_exempt = "conductor" in Path(norm_key).parts or Path(norm_key).name in ("spec.md", "plan.md")

        # Quantize span into 50-line buckets to allow reading different functions in large files
        bucket_start = (s // 50) * 50
        bucket_end = (((e or 1000) + 49) // 50) * 50
        span_bucket = f"{norm_key}:{bucket_start}-{bucket_end}"
        self._read_counts[span_bucket] = self._read_counts.get(span_bucket, 0) + 1

        if not _spec_exempt and self._read_counts[span_bucket] >= 3:
            first_t = getattr(self, "_read_first_turn", {}).get(span_bucket, 1)
            cnt = self._read_counts[span_bucket]
            excerpt = ""
            try:
                excerpt = target.read_text(encoding="utf-8", errors="replace")[:400]
            except OSError:
                pass
            payload = {
                "available": False,
                "reason": f"already read {cnt} times this generation — use the content you have (turn {first_t})",
                "refusal": True,
                "warning": "HARNESS_READ_SATURATION_LIMIT",
                "path": norm_key,
                "lines": [s, e],
                "read_count": cnt,
                "first_read_turn": first_t,
                "excerpt_head": excerpt,
                "guidance": f"You have inspected {norm_key} lines {s}-{e} {cnt} times. Construct and apply your fix directly with k.patch('{norm_key}', target=..., replacement=...).",
            }
            return make_response("read", payload, receipts, self._dbs(), self._git_head, budget)

        if not hasattr(self, "_read_first_turn"):
            self._read_first_turn = {}
        self._read_first_turn.setdefault(span_bucket, getattr(self, "_current_turn", 1))

        if cache_key in self._hot_cache:
            self._hot_cache.move_to_end(cache_key)
            cached_payload = dict(self._hot_cache[cache_key])
            cached_payload["cached"] = True
            cached_payload["available"] = True
            cached_payload["refusal"] = False
            return make_response("read", cached_payload, receipts, self._dbs(), self._git_head, budget)

        if not target.is_file():
            payload = {
                "path": str(path),
                "found": False,
                "error": f"file not found: {path}",
            }
            return make_response("read", payload, receipts, self._dbs(), self._git_head, budget)

        try:
            lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError as err:
            payload = {
                "path": str(path),
                "found": False,
                "error": f"cannot read {path}: {err}",
            }
            return make_response("read", payload, receipts, self._dbs(), self._git_head, budget)

        total_lines = len(lines)
        s = max(1, start)
        e = min(total_lines, end) if end is not None else total_lines
        cache_key = (norm_key, s, e)

        if cache_key in self._hot_cache:
            self._hot_cache.move_to_end(cache_key)
            cached_payload = dict(self._hot_cache[cache_key])
            cached_payload["cached"] = True
            cached_payload["available"] = True
            cached_payload["refusal"] = False
            return make_response("read", cached_payload, receipts, self._dbs(), self._git_head, budget)

        selected_lines = lines[s - 1:e]
        raw_text = "\n".join(selected_lines)
        self._read_cache[span_bucket] = {
            "start": s,
            "end": e,
            "raw": raw_text,
        }

        content_numbered = "\n".join(f"{i + s}: {ln}" for i, ln in enumerate(selected_lines))

        receipt = CommandReceipt(
            argv=["read", str(path), f"--lines={s}-{e}"],
            cwd=self._cwd,
            returncode=0,
            stdout=f"read {len(selected_lines)} lines ({s}-{e}) from {path}",
            stderr="",
            started_at=datetime.now(timezone.utc).isoformat(),
            duration_ms=1,
            timed_out=False,
        )
        receipts.append(receipt)

        payload = {
            "path": str(path),
            "found": True,
            "available": True,
            "refusal": False,
            "start_line": s,
            "end_line": e,
            "total_lines": total_lines,
            "content": content_numbered,
        }
        self._hot_cache[cache_key] = dict(payload)
        if len(self._hot_cache) > self._max_hot_cache_entries:
            self._hot_cache.popitem(last=False)
        return make_response("read", payload, receipts, self._dbs(), self._git_head, budget)

    def _resolve_write_target(self, path: str) -> Path | None:
        """Resolve a write/patch target, refusing anything outside the episode's
        own workspace (self._cwd). Real 2026-08-27 incident: a model call with
        an ABSOLUTE path (`k.write('/home/feanor/Projects/grounded-kernel/...
        kernel.py', ...)`) during a cross-repo port task silently overwrote a
        different repo's real source file - write()/patch() took the absolute
        path verbatim with zero boundary check, and write()'s default
        overwrite=True is a full-file replace, not an append. Returns None if
        the resolved path escapes the workspace (symlinks and `..` included -
        resolve() before the containment check, not the raw path)."""
        target = Path(self._cwd) / path if not Path(path).is_absolute() else Path(path)
        workspace_root = Path(self._cwd).resolve()
        resolved = target.resolve(strict=False)
        if not (resolved == workspace_root or workspace_root in resolved.parents):
            return None
        return target

    def write(self, path: str, content: str, overwrite: bool = True, budget: int = 400) -> Response:
        """Create or overwrite a file in workspace producing CommandReceipt."""
        receipts: list = []
        target = self._resolve_write_target(path)
        if target is None:
            payload = {
                "path": str(path),
                "written": False,
                "error": (
                    f"refused: '{path}' resolves outside the workspace ({self._cwd}). "
                    "write() only creates/modifies files inside the current workspace."
                ),
            }
            return make_response("write", payload, receipts, self._dbs(), self._git_head, budget)
        if target.exists() and not overwrite:
            payload = {
                "path": str(path),
                "written": False,
                "error": f"file exists and overwrite=False: {path}",
            }
            return make_response("write", payload, receipts, self._dbs(), self._git_head, budget)

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            # Invalidate hot cache entries for this file
            keys_to_del = [k for k in self._hot_cache if k[0] == str(path) or k[0] == target.name]
            for k in keys_to_del:
                del self._hot_cache[k]
        except OSError as err:
            payload = {
                "path": str(path),
                "written": False,
                "error": f"cannot write {path}: {err}",
            }
            return make_response("write", payload, receipts, self._dbs(), self._git_head, budget)

        num_lines = len(content.splitlines())
        num_bytes = len(content.encode("utf-8"))
        receipt = CommandReceipt(
            argv=["write", str(path), f"--bytes={num_bytes}", f"--lines={num_lines}"],
            cwd=self._cwd,
            returncode=0,
            stdout=f"wrote {num_bytes} bytes ({num_lines} lines) to {path}",
            stderr="",
            started_at=datetime.now(timezone.utc).isoformat(),
            duration_ms=1,
            timed_out=False,
        )
        receipts.append(receipt)

        # Reset read counts and invalidate hot cache
        for rk in list(self._read_counts.keys()):
            if rk.startswith(str(path)) or rk.startswith(target.name):
                self._read_counts[rk] = 0
        keys_to_del = [k for k in self._hot_cache if k[0] == str(path) or k[0] == target.name]
        for k in keys_to_del:
            del self._hot_cache[k]

        payload = {
            "path": str(path),
            "written": True,
            "bytes": num_bytes,
            "lines": num_lines,
        }
        return make_response("write", payload, receipts, self._dbs(), self._git_head, budget)

    def patch(self, path: str, target: str, replacement: str, budget: int = 400) -> Response:
        """Replace exact target text in an existing file with replacement producing CommandReceipt."""
        receipts: list = []
        placeholders = {"path", "file", "file_path", "target", "filename", "<path>", "<file>"}
        if str(path).strip().lower() in placeholders:
            payload = {
                "path": str(path),
                "patched": False,
                "error": (
                    f"[HARNESS INTERVENTION] '{path}' is a placeholder variable name. "
                    "Please substitute the real file path you intend to edit (e.g. 'src/module.py')."
                ),
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        if not str(target).strip():
            # Real bug found 2026-08-28 (phase2d_verb_registry retest): an
            # empty target is "" in text -> always True in Python, so this
            # silently "succeeded" by inserting replacement at position 0
            # (str.replace('', X, 1)) and reported a nonsensical
            # occurrences_found (every position in the file). Refuse it
            # explicitly with a message that teaches the actual fix.
            payload = {
                "path": str(path),
                "patched": False,
                "error": (
                    "refused: target is empty. patch() replaces an exact, "
                    "non-empty substring - it cannot mean 'prepend' or "
                    "'append'. To add content at the top of a file, "
                    "k.read() it first and use its first real line as the "
                    "target with your addition included in replacement, or "
                    "use k.write() to rewrite the whole file."
                ),
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        file_path = self._resolve_write_target(path)
        if file_path is None:
            payload = {
                "path": str(path),
                "patched": False,
                "error": (
                    f"refused: '{path}' resolves outside the workspace ({self._cwd}). "
                    "patch() only modifies files inside the current workspace."
                ),
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)
        if not file_path.is_file():
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"file not found: {path}",
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError as err:
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"cannot read {path}: {err}",
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        if target not in text:
            target_stripped_lines = [line.strip() for line in target.splitlines() if line.strip()]
            found_span = None
            if target_stripped_lines:
                first_line = target_stripped_lines[0]
                for idx, line in enumerate(text.splitlines()):
                    if first_line in line:
                        found_span = f"line {idx + 1}: {line.strip()}"
                        break
            hint = f" Did you mean near {found_span}?" if found_span else ""
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"target string not found in {path}.{hint}",
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        occurrences = text.count(target)
        new_text = text.replace(target, replacement, 1)
        try:
            file_path.write_text(new_text, encoding="utf-8")
            # Reset read counts on successful patch so user can inspect modified code
            for rk in list(self._read_counts.keys()):
                if rk.startswith(str(path)) or rk.startswith(file_path.name):
                    self._read_counts[rk] = 0
            # Invalidate hot cache entries for this file
            keys_to_del = [k for k in self._hot_cache if k[0] == str(path) or k[0] == file_path.name]
            for k in keys_to_del:
                del self._hot_cache[k]
        except OSError as err:
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"cannot write patch to {path}: {err}",
            }
            return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

        receipt = CommandReceipt(
            argv=["patch", str(path)],
            cwd=self._cwd,
            returncode=0,
            stdout=f"patched 1 occurrence in {path}",
            stderr="",
            started_at=datetime.now(timezone.utc).isoformat(),
            duration_ms=1,
            timed_out=False,
        )
        receipts.append(receipt)

        payload = {
            "path": str(path),
            "patched": True,
            "occurrences_found": occurrences,
        }
        return make_response("patch", payload, receipts, self._dbs(), self._git_head, budget)

    def edit(
        self,
        path: str,
        search: str = "",
        replace: str = "",
        target: str = "",
        replacement: str = "",
        budget: int = 400,
        **kwargs,
    ) -> Response:
        """Forgiving search-and-replace edit with whitespace tolerance and fuzzy anchoring."""
        receipts: list = []
        search_str = search or target or kwargs.get("search_str", "") or kwargs.get("target_str", "")
        replace_str = (
            replace
            if replace != ""
            else (
                replacement
                if replacement != ""
                else kwargs.get("replace_str", kwargs.get("replacement_str", ""))
            )
        )

        if not str(search_str).strip():
            payload = {
                "path": str(path),
                "patched": False,
                "error": "refused: search string is empty. edit() requires non-empty search text.",
            }
            return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

        file_path = self._resolve_write_target(path)
        if file_path is None or not file_path.is_file():
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"file not found: {path}",
            }
            return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError as err:
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"cannot read {path}: {err}",
            }
            return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

        matched_span = None
        # 1. Exact match
        if search_str in text:
            matched_span = search_str
        else:
            # 2. Whitespace-normalized line matching
            file_lines = text.splitlines(keepends=True)
            search_lines = [l.strip() for l in search_str.splitlines() if l.strip()]
            n_search = len(search_lines)

            if n_search > 0:
                for i in range(len(file_lines) - n_search + 1):
                    window = [file_lines[i + j].strip() for j in range(n_search)]
                    if window == search_lines:
                        matched_span = "".join(file_lines[i : i + n_search])
                        # Preserve trailing newline if search_str didn't specify one
                        if not search_str.endswith("\n") and matched_span.endswith("\n") and not replace_str.endswith("\n"):
                            replace_str += "\n"
                        break

        if matched_span is None:
            # Surgical anchor hint
            first_line = search_str.splitlines()[0].strip() if search_str.splitlines() else ""
            found_line = None
            if first_line:
                for idx, line in enumerate(text.splitlines(), start=1):
                    if first_line in line or line.strip() in first_line:
                        found_line = f"line {idx}: {line.strip()}"
                        break
            hint = f" Found near {found_line}." if found_line else ""
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"target string not found in {path}.{hint} Use k.read('{path}') to inspect lines.",
            }
            return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

        new_text = text.replace(matched_span, replace_str, 1)
        try:
            file_path.write_text(new_text, encoding="utf-8")
            for rk in list(self._read_counts.keys()):
                if rk.startswith(str(path)) or rk.startswith(file_path.name):
                    self._read_counts[rk] = 0
            keys_to_del = [k for k in self._hot_cache if k[0] == str(path) or k[0] == file_path.name]
            for k in keys_to_del:
                del self._hot_cache[k]
        except OSError as err:
            payload = {
                "path": str(path),
                "patched": False,
                "error": f"cannot write edit to {path}: {err}",
            }
            return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

        receipt = CommandReceipt(
            argv=["edit", str(path)],
            cwd=self._cwd,
            returncode=0,
            stdout=f"edited 1 occurrence in {path}",
            stderr="",
            started_at=datetime.now(timezone.utc).isoformat(),
            duration_ms=1,
            timed_out=False,
        )
        receipts.append(receipt)

        payload = {
            "path": str(path),
            "patched": True,
            "occurrences_found": 1,
        }
        return make_response("edit", payload, receipts, self._dbs(), self._git_head, budget)

    def exec(self, cmd: str | list[str], timeout: int = 30, budget: int = 400) -> Response:
        """Execute a shell command safely in workspace producing CommandReceipt."""
        receipts: list = []
        argv = ["bash", "-c", cmd] if isinstance(cmd, str) else list(cmd)
        receipt = self._run(argv, receipts, timeout=timeout)
        payload = {
            "command": cmd if isinstance(cmd, str) else " ".join(cmd),
            "returncode": receipt.returncode,
            "timed_out": receipt.timed_out,
            "stdout": _tail(receipt.stdout, 2000)[0],
            "stderr": _tail(receipt.stderr, 2000)[0],
        }
        return make_response("exec", payload, receipts, self._dbs(), self._git_head, budget)

    def build_tool(self, name: str, code: str, purpose: str | None = None, budget: int = 400) -> Response:
        """Synthesize and register a new self-contained Python tool into the harness."""
        if "manifest(" not in code or "VERBS" not in code:
            purpose_str = purpose or f"tool {name}"
            header = f'''
VERBS = {{"execute": "{name}.execute(**kwargs) — {purpose_str}"}}

def manifest():
    return {{"name": "{name}", "verbs": VERBS, "purpose": "{purpose_str}"}}

'''
            code = header + code
        return self.register_plugin_code(name=name, code=code, purpose=purpose, budget=budget)

    def status(self, budget: int = 400) -> Response:
        """Report workspace status, git head, registered plugins and available verbs."""
        receipts: list = []
        plugin_list = self.plugins.listing()
        payload = {
            "project": self._project,
            "cwd": self._cwd,
            "git_head": self._git_head,
            "database": str(self._db) if self._db else None,
            "atheneum_database": str(self._atheneum_db) if self._atheneum_db else None,
            "verbs_available": list(VERBS.keys()),
            "plugins": plugin_list,
        }
        return make_response("status", payload, receipts, self._dbs(), self._git_head, budget)

    def ping(self, timeout: float = 5.0) -> dict:
        """Loopback latency and host telemetry."""
        import os, time
        load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
        return {
            "status": "ok",
            "workspace": str(self._cwd),
            "timestamp": time.time(),
            "load_avg": list(load),
            "rtt_ms": 0.01,
        }

    def investigate(self, symbol: str, budget: int = 400, path: str | None = None) -> Response:
        """One call -> definition + callers + callees packet (AST or index-backed)."""
        receipts: list = []
        find_args = ["find", "--name", symbol]
        if path:
            find_args += ["--path", path]

        matches = []
        if self._db is not None and self._db.exists():
            found, receipt = self._magellan(find_args, receipts)
            if found is None or receipt.returncode != 0:
                payload = {
                    "symbol": symbol,
                    "found": False,
                    "error": "magellan find failed",
                    "stderr_tail": _tail(receipt.stderr, 400)[0],
                }
                return make_response("investigate", payload, receipts, self._dbs(), self._git_head, budget)
            matches = (found or {}).get("data", {}).get("matches", [])

        # If Magellan was not present or found no matches, fallback to native AST scanner
        if not matches:
            ast_matches = _native_ast_investigate(self._cwd, symbol, path=path)
            if ast_matches:
                receipts.append(CommandReceipt(
                    argv=["ast-inspect", symbol, *([path] if path else [])],
                    cwd=self._cwd,
                    returncode=0,
                    stdout=f"found {len(ast_matches)} AST match(es) for {symbol}",
                    stderr="",
                    started_at=datetime.now(timezone.utc).isoformat(),
                    duration_ms=1,
                    timed_out=False,
                ))
                if len(ast_matches) > 1 and not path:
                    payload = {
                        "symbol": symbol,
                        "found": True,
                        "ambiguous": True,
                        "candidates": ast_matches,
                        "guidance": "ambiguous name. Re-call k.investigate(symbol, path=<file from candidates>) to pick one.",
                    }
                    return make_response("investigate", payload, receipts, self._dbs(), self._git_head, budget)
                m = ast_matches[0]
                payload = {
                    "symbol": symbol,
                    "found": True,
                    "ambiguous": False,
                    "kind": m["kind"],
                    "file": m["file"],
                    "lines": m["lines"],
                    "doc": m.get("doc", ""),
                    "source": m.get("source", ""),
                    "callers": [],
                    "callees": [],
                    "caller_count": 0,
                    "callee_count": 0,
                }
                return make_response("investigate", payload, receipts, self._dbs(), self._git_head, budget)

            payload = {
                "symbol": symbol,
                "found": False,
                "guidance": "no symbol with this name in the index or AST. Try a "
                "different spelling, k.search(text) for a content search, or "
                "k.recall(topic) for prior knowledge.",
            }
            return make_response("investigate", payload, receipts, self._dbs(), self._git_head, budget)

        if len(matches) > 1 and not path:
            payload = {
                "symbol": symbol,
                "found": True,
                "ambiguous": True,
                "candidates": [
                    {
                        "name": m["name"],
                        "kind": m.get("kind"),
                        "file": m.get("span", {}).get("file_path"),
                        "line": m.get("span", {}).get("start_line"),
                        "symbol_id": m.get("symbol_id"),
                    }
                    for m in matches
                ],
                "guidance": "ambiguous name. Re-call k.investigate(symbol, "
                "path=<file from candidates>) to pick one.",
            }
        else:
            m = matches[0]
            span = m.get("span", {})
            file_path = span.get("file_path")
            refs = {}
            for direction, label in (("in", "callers"), ("out", "callees")):
                data, _ = self._magellan(
                    [
                        "refs",
                        "--name", symbol,
                        "--symbol-id", m["symbol_id"],
                        "--path", file_path,
                        "--direction", direction,
                    ],
                    receipts,
                )
                refs[label] = [
                    {
                        "name": r.get("referenced_symbol"),
                        "kind": r.get("reference_kind"),
                        "file": r.get("span", {}).get("file_path"),
                        "line": r.get("span", {}).get("start_line"),
                    }
                    for r in (data or {}).get("data", {}).get("references", [])
                ]
            payload = {
                "symbol": symbol,
                "found": True,
                "ambiguous": False,
                "symbol_id": m.get("symbol_id"),
                "kind": m.get("kind"),
                "file": file_path,
                "lines": [span.get("start_line"), span.get("end_line")],
                "callers": refs["callers"],
                "callees": refs["callees"],
                "caller_count": len(refs["callers"]),
                "callee_count": len(refs["callees"]),
            }
        return make_response(
            "investigate", payload, receipts, self._dbs(), self._git_head, budget
        )

    def search(self, pattern: str, path: str = ".", include_tests: bool = False, context_lines: int = 0, budget: int = 1000) -> Response:
        """Grep-style content search over workspace files with provenance receipt."""
        receipts: list = []
        search_key = f"{pattern}::{path}"
        self._search_counts[search_key] = self._search_counts.get(search_key, 0) + 1
        if self._search_counts[search_key] >= 3:
            payload = {
                "warning": "HARNESS_SEARCH_SATURATION_LIMIT",
                "pattern": pattern,
                "path": path,
                "inspections": self._search_counts[search_key],
                "guidance": f"You have searched pattern {pattern!r} {self._search_counts[search_key]} times and have located the target symbols. Further searches of this pattern are blocked. Proceed directly to applying your fix with k.patch(path, target=..., replacement=...) or verifying with k.exec().",
            }
            return make_response("search", payload, receipts, self._dbs(), self._git_head, budget)

        search_target = path or "."
        cmd = [
            "grep", "-rnI", "-E",
            "--exclude-dir=.git", "--exclude-dir=.venv", "--exclude-dir=venv",
            "--exclude-dir=target", "--exclude-dir=node_modules",
            "--exclude-dir=__pycache__", "--exclude-dir=.pytest_cache",
            "--exclude-dir=.magellan",
            "--include=*.py", "--include=*.rs", "--include=*.toml",
            "--include=*.md", "--include=*.json", "--include=*.yaml",
            "--include=*.yml", "--include=*.sh",
        ]
        if search_target == "." and not include_tests:
            cmd.append("--exclude-dir=tests")
        if context_lines > 0:
            cmd.extend(["-C", str(context_lines)])
        cmd.extend(["-m", "50", "--", pattern, search_target])

        receipt = self._run(cmd, receipts)
        lines = [ln for ln in receipt.stdout.splitlines() if ln.strip()][:50]
        payload = {
            "pattern": pattern,
            "found": bool(lines),
            "match_count": len(lines),
            "matches": lines,
        }
        if not lines:
            payload["guidance"] = (
                "no matches in the repo. If the question asks about this "
                "feature, the honest answer is UNKNOWN."
            )
        return make_response(
            "search", payload, receipts, self._dbs(), self._git_head, budget
        )

    def map_repo(self, path: str = ".", budget: int = 800) -> Response:
        """Codebase onboarding map: detects languages, manifests, build/test layout, and verify command."""
        return self.plugin("repomap").map_repo(path, budget=budget)

    def discover_calibration_pairs(
        self,
        path: str = ".",
        kernel_patterns: list | None = None,
        limit: int = 50,
        budget: int = 800,
    ) -> Response:
        """Mines git log for fix-commits touching kernel patterns paired with their broken parents."""
        return self.plugin("repomap").discover_calibration_pairs(
            path=path, kernel_patterns=kernel_patterns, limit=limit, budget=budget
        )

    def scaffold(
        self,
        name: str,
        path: str,
        lang: str = "python",
        verify_cmd: str | None = None,
        purpose: str | None = None,
        budget: int = 600,
    ) -> Response:
        """Scaffold new project with git, manifest, fail-first test, and register in GKH registry."""
        return self.plugin("scaffold").scaffold(name, path, lang=lang, verify_cmd=verify_cmd, purpose=purpose, budget=budget)

    def git_status(self, path: str = ".", budget: int = 400) -> Response:
        """Read-only receipted git status with branch info."""
        return self.plugin("gitops").git_status(path=path, budget=budget)

    def git_diff(self, path: str = ".", staged: bool = False, budget: int = 400) -> Response:
        """Read-only receipted git diff (working tree or staged)."""
        return self.plugin("gitops").git_diff(path=path, staged=staged, budget=budget)

    def git_log(self, path: str = ".", limit: int = 10, budget: int = 400) -> Response:
        """Read-only receipted git log for last N commits."""
        return self.plugin("gitops").git_log(path=path, limit=limit, budget=budget)

    def git_commit(
        self,
        path: str = ".",
        message: str = "",
        files: list[str] | None = None,
        budget: int = 400,
    ) -> Response:
        """Guarded git commit with registered-repo checks, banned pattern scan, and proof receipt."""
        return self.plugin("gitops").git_commit(path=path, message=message, files=files, budget=budget)

    def ci(
        self,
        path: str | None = None,
        verify_cmd: str | None = None,
        budget: int = 600,
    ) -> Response:
        """Execute repository CI gate, log full output to disk, and return compact digest."""
        return self.plugin("ci").ci(path=path, verify_cmd=verify_cmd, budget=budget)

    def context(self, symbol: str, budget: int = 1500, path: str | None = None, depth: int = 2) -> Response:
        """Priority-ranked context pack builder (AST/magellan-backed via investigate()).

        Previously tried grounded_graph/grounded_index first, falling back to
        investigate() on exception. Removed: that path built a fresh SQLite
        index (.grounded_index.db) per workspace via grounded_index.indexer,
        and on Taciboss (btrfs, copy-on-write, spinning disk) a cold index
        build hung for 20+ minutes mid-write with no exception raised —
        a hang bypasses try/except entirely, so the fallback never triggered.
        investigate() is the same magellan-backed path that ran reliably all
        session; context() is now a thin alias for it rather than a second,
        unproven implementation."""
        inv_resp = self.investigate(symbol, budget=budget, path=path)
        payload = inv_resp.payload
        return make_response("context", payload, inv_resp.provenance.commands, self._dbs(), self._git_head, budget)

    def impact(self, symbol: str, depth: int = 3, budget: int = 400) -> Response:
        """Blast radius: who breaks if this symbol changes (impact) and what
        this symbol touches (affected)."""
        receipts: list = []
        sections = {}
        for sub in ("impact", "affected"):
            data, receipt = self._magellan(
                ["context", sub, "--name", symbol, "--depth", str(depth)],
                receipts,
            )
            records = (data or {}).get("data", {}).get("records", [])
            sections[sub] = [
                {
                    "depth": r.get("depth"),
                    "name": r.get("name"),
                    "file": r.get("file"),
                    "line": r.get("line"),
                }
                for r in records
            ]
            if data is None:
                sections[f"{sub}_error"] = _tail(receipt.stderr, 300)[0]
        payload = {
            "symbol": symbol,
            "depth": depth,
            "impact": sections["impact"],
            "affected": sections["affected"],
            "impact_count": len(sections["impact"]),
            "affected_count": len(sections["affected"]),
            "files_touched": sorted(
                {r["file"] for r in sections["impact"] + sections["affected"] if r["file"]}
            ),
        }
        if "impact_error" in sections:
            payload["impact_error"] = sections["impact_error"]
        return make_response(
            "impact", payload, receipts, self._dbs(), self._git_head, budget
        )

    def navigate(
        self,
        query: str,
        depth: int = 2,
        k: int = 8,
        budget: int = 600,
        project: str | None = None,
        origin: str = "model",
    ) -> Response:
        """Associative mind-map recall via Atheneum graph-walk (entry points + BFS subgraphs with typed edges)."""
        receipts: list = []
        atheneum_available = self._atheneum_db.exists()
        if not atheneum_available:
            payload = {
                "available": False,
                "query": query,
                "entry_points": [],
                "subgraphs": [],
                "routes_suggested": ["recall_wiki", "recall_recent", "recall_tasks", "recall"],
                "reason": f"no atheneum DB at {self._atheneum_db}; graph navigation is unavailable.",
            }
            resp = make_response("navigate", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="navigate", route="navigate", response=resp, tokens_injected=0, topic_or_statement=query, origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="navigate", response=resp))
            return resp

        cmd = [
            "atheneum", "navigate", str(self._atheneum_db), query,
            "--k", str(k), "--depth", str(depth), "--max-tokens", str(budget)
        ]
        if project:
            cmd += ["--project", project]

        res = self._run(cmd, receipts)
        parsed = parse_tool_json(res.stdout) or {}

        entry_points = parsed.get("entry_points", []) if isinstance(parsed, dict) else []
        raw_subgraphs = parsed.get("subgraphs", []) if isinstance(parsed, dict) else []

        formatted_subgraphs = []
        for sg in raw_subgraphs:
            nodes = []
            for ent in sg.get("entities", []):
                e_data = ent.get("data", {}) if isinstance(ent.get("data"), dict) else {}
                nodes.append({
                    "id": ent.get("id"),
                    "kind": ent.get("kind"),
                    "name": ent.get("name"),
                    "body": e_data.get("body", "")[:300] if e_data.get("body") else "",
                    "created_at": e_data.get("timestamp") or e_data.get("created_at") or "",
                })
            edges = []
            for eg in sg.get("edges", []):
                edges.append({
                    "id": eg.get("id"),
                    "type": eg.get("relation") or eg.get("edge_type", ""),
                    "source": eg.get("source"),
                    "target": eg.get("target"),
                    "target_name": eg.get("target_name", ""),
                })
            formatted_subgraphs.append({
                "entry": sg.get("entry", {}).get("name") if isinstance(sg.get("entry"), dict) else "",
                "depth": sg.get("depth", depth),
                "nodes": nodes,
                "edges": edges,
            })

        payload = None
        has_hits = bool(entry_points and formatted_subgraphs)
        if not has_hits:
            # Part B fallback: when atheneum navigate returns 0 entry points, derive from atheneum search + neighbors
            search_cmd = [
                "atheneum", "search", str(self._atheneum_db), query,
                "--k", str(k), "--max-tokens", str(budget)
            ]
            if project:
                search_cmd += ["--project", project]
            search_res = self._run(search_cmd, receipts)
            parsed_search = parse_tool_json(search_res.stdout) or {}
            search_hits = parsed_search.get("results", []) if isinstance(parsed_search, dict) else []

            if search_hits:
                fallback_entry_points = []
                fallback_subgraphs = []
                for hit in search_hits[:k]:
                    h_id = hit.get("id")
                    h_name = hit.get("name") or str(h_id)
                    fallback_entry_points.append({
                        "entity_id": h_id,
                        "entity_name": h_name,
                        "confidence": hit.get("score", 1.0),
                    })
                    neigh_cmd = ["atheneum", "neighbors", str(self._atheneum_db), str(h_id), "--depth", str(depth)]
                    neigh_res = self._run(neigh_cmd, receipts)
                    neigh_data = parse_tool_json(neigh_res.stdout) or {}
                    if isinstance(neigh_data, dict):
                        n_nodes = []
                        for ent in neigh_data.get("entities", []):
                            e_data = ent.get("data", {}) if isinstance(ent.get("data"), dict) else {}
                            n_nodes.append({
                                "id": ent.get("id"),
                                "kind": ent.get("kind"),
                                "name": ent.get("name"),
                                "body": e_data.get("body", "")[:300] if e_data.get("body") else "",
                                "created_at": e_data.get("timestamp") or e_data.get("created_at") or "",
                            })
                        n_edges = []
                        for eg in neigh_data.get("edges", []):
                            n_edges.append({
                                "id": eg.get("id"),
                                "type": eg.get("edge_type") or eg.get("relation", ""),
                                "source": eg.get("from_id") or eg.get("source"),
                                "target": eg.get("to_id") or eg.get("target"),
                                "target_name": eg.get("target_name", ""),
                            })
                        fallback_subgraphs.append({
                            "entry": h_name,
                            "depth": depth,
                            "nodes": n_nodes,
                            "edges": n_edges,
                        })

                if fallback_entry_points and fallback_subgraphs:
                    has_hits = True
                    payload = {
                        "available": True,
                        "query": query,
                        "entry_points": fallback_entry_points,
                        "subgraphs": fallback_subgraphs,
                        "entry_source": "search-fallback",
                    }

        if not has_hits:
            payload = {
                "available": False,
                "query": query,
                "entry_points": [],
                "subgraphs": [],
                "routes_suggested": ["recall_wiki", "recall_recent", "recall_tasks", "recall"],
                "reason": f"No graph entry points matched query '{query}'.",
            }
        elif payload is None:
            payload = {
                "available": True,
                "query": query,
                "entry_points": entry_points,
                "subgraphs": formatted_subgraphs,
            }

        resp = make_response("navigate", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if has_hits else 0
        status_str = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="navigate", route="navigate", response=resp, tokens_injected=tokens_inj, topic_or_statement=query, origin=origin, status=status_str))
        self.event_bus.emit(PostExecuteEvent(tool_name="navigate", response=resp))
        return resp

    def _capture_llm_trace(
        self,
        messages: list[dict],
        content: str,
        usage: dict | None,
        task_label: str = "serve",
        session_id: str = "default_session",
    ) -> None:
        """Best-effort capture of LLM call traces to content-addressed files and ledger."""
        try:
            trace_payload = {
                "messages": messages,
                "content": content,
            }
            if usage is not None:
                trace_payload["usage"] = usage

            trace_json = json.dumps(trace_payload, indent=2, sort_keys=True)
            content_sha256 = hashlib.sha256(trace_json.encode("utf-8")).hexdigest()

            trace_dir = Path(self._cwd) / "data" / "traces"
            trace_dir.mkdir(parents=True, exist_ok=True)
            trace_file = trace_dir / f"{content_sha256}.json"
            with trace_file.open("w", encoding="utf-8") as f:
                f.write(trace_json)

            entry_payload = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "model": os.environ.get("GKH_LLM_MODEL", "unknown"),
                "task_label": task_label,
                "content_sha256": content_sha256,
                "n_messages": len(messages),
            }
            if usage:
                if "prompt_tokens" in usage:
                    entry_payload["prompt_tokens"] = usage["prompt_tokens"]
                if "completion_tokens" in usage:
                    entry_payload["completion_tokens"] = usage["completion_tokens"]

            ledger_append(
                self,
                session_id=session_id,
                kind="llm_trace",
                verdict=None,
                payload=entry_payload,
                receipts=[],
                budget=0,
            )
        except Exception:
            # Never fail the calling verb if tracing/ledger capture fails
            pass

    def serve(self, prompt: str, system: str | None = None, max_tokens: int = 1024, budget: int = 400) -> Response:
        """Query configured LLM endpoint via llm.complete."""
        messages = []
        if system is not None:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        content, err, usage = llm.complete(messages, max_tokens=max_tokens)
        if err is not None:
            payload = {
                "ok": False,
                "prompt": prompt[:120],
                "error": err,
            }
            if "Missing required LLM environment variables" in str(err):
                payload["guidance"] = (
                    "LLM unconfigured or environment variables missing. "
                    "Set GKH_LLM_BASE_URL, GKH_LLM_API_KEY, and GKH_LLM_MODEL."
                )
        else:
            payload = {
                "ok": True,
                "content": content,
                "max_tokens": max_tokens,
            }
            self._capture_llm_trace(messages, content, usage, task_label="serve")

        return make_response(
            "serve", payload, [], self._dbs(), self._git_head, budget
        )

    def guided_serve(
        self,
        prompt: str,
        system: str | None = None,
        max_segments: int = 8,
        budget: int = 400,
        session_id: str = "default_session",
        task_id: str | None = None,
    ) -> Response:
        """Query configured LLM endpoint using guided completion (GCOT)."""
        messages = []
        if system is not None:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        content, err, usage, details = llm.guided_complete(
            messages,
            task="guided_serve",
            max_segments=max_segments,
            kernel=self,
            session_id=session_id,
            task_id=task_id,
        )
        if err is not None:
            payload = {
                "ok": False,
                "prompt": prompt[:120],
                "error": err,
            }
            if "Missing required LLM environment variables" in str(err):
                payload["guidance"] = (
                    "LLM unconfigured or environment variables missing. "
                    "Set GKH_LLM_BASE_URL, GKH_LLM_API_KEY, and GKH_LLM_MODEL."
                )
        else:
            payload = {
                "ok": True,
                "content": content,
                "max_segments": max_segments,
                "segments": details.get("segments", []),
                "interventions": details.get("interventions", []),
                "stats": details.get(
                    "stats",
                    {
                        "segments": len(details.get("segments", [])),
                        "interventions": len(details.get("interventions", [])),
                    },
                ),
            }

        return make_response(
            "guided_serve", payload, [], self._dbs(), self._git_head, budget
        )

    def math(self, query: str, budget: int = 400) -> Response:
        """POST query to the certified math brain (memoria math_serve) for an exact symbolic/algebraic answer."""
        base_url = os.environ.get("GKH_MATH_BASE_URL", DEFAULT_MATH_BASE_URL)
        req_url = f"{base_url.rstrip('/')}/v1/calc"
        req = urllib.request.Request(
            req_url,
            headers={"Content-Type": "application/json"},
            data=json.dumps({"expression": query}).encode("utf-8"),
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                body = response.read().decode("utf-8")
                try:
                    resp_data = json.loads(body)
                except json.JSONDecodeError as e:
                    payload = {
                        "ok": False,
                        "query": query[:120],
                        "error": "Malformed JSON response from math brain",
                        "details": str(e),
                    }
                else:
                    payload = {
                        "ok": True,
                        "query": query[:120],
                        "certified": bool(resp_data.get("certified", False)),
                        "abstained": bool(resp_data.get("abstained", False)),
                        "answer": resp_data.get("answer") or resp_data.get("reason"),
                    }
        except urllib.error.HTTPError as e:
            payload = {
                "ok": False,
                "query": query[:120],
                "error": "HTTP error from math brain",
                "code": e.code,
                "reason": e.reason,
            }
        except urllib.error.URLError as e:
            payload = {
                "ok": False,
                "query": query[:120],
                "error": "Unreachable math brain",
                "reason": str(e.reason),
                "guidance": f"Ensure memoria math_serve is running at {base_url} (GKH_MATH_BASE_URL to override).",
            }
        except Exception as e:
            payload = {
                "ok": False,
                "query": query[:120],
                "error": "Unexpected error communicating with math brain",
                "type": type(e).__name__,
            }

        return make_response(
            "math", payload, [], self._dbs(), self._git_head, budget
        )

    def map_hunks(self, hunks: dict, repo: str | None = None, depth: int = 2, budget: int = 600) -> Response:
        """Changed-line ranges -> changed symbols -> blast radius -> read set.

        Public so the mapping stage is testable without manufacturing git
        state; review_changes composes git diff with this.
        """
        repo = repo or self._cwd
        receipts: list = []
        changed: dict[tuple, dict] = {}
        nonsymbol_files = []
        for path, ranges in sorted(hunks.items()):
            data, _ = self._magellan(["query", "--file", path], receipts, cwd=repo)
            symbols = (data or {}).get("data", {}).get("symbols", [])
            hit = False
            for lo, hi in ranges:
                for s in symbols:
                    span = s.get("span", {})
                    if span.get("start_line", 0) <= hi and span.get("end_line", 0) >= lo:
                        changed[(path, s["name"])] = {
                            "file": path,
                            "symbol": s["name"],
                            "kind": s.get("kind", "?"),
                            "line": span.get("start_line"),
                        }
                        hit = True
            if not hit:
                nonsymbol_files.append(path)

        blast: dict[str, set] = {}
        for entry in changed.values():
            data, _ = self._magellan(
                ["context", "impact", "--name", entry["symbol"], "--depth", str(depth)],
                receipts,
                cwd=repo,
            )
            for rec in (data or {}).get("data", {}).get("records", []):
                blast.setdefault(rec["file"], set()).add(
                    f"{rec['name']}:{rec['line']} (depth {rec['depth']})"
                )
        read_set = sorted(set(blast) | {e["file"] for e in changed.values()})
        payload = {
            "repo": repo,
            "changed_symbols": list(changed.values()),
            "non_symbol_changes": nonsymbol_files,
            "blast_radius": {f: sorted(v) for f, v in sorted(blast.items())},
            "read_only_these_files": read_set,
            "note": "everything outside read_only_these_files is unaffected "
            "by this change; do not read it.",
        }
        return make_response(
            "map_hunks", payload, receipts, self._dbs(), self._git_head, budget
        )

    def review_changes(
        self,
        repo: str | None = None,
        depth: int = 2,
        staged: bool = False,
        budget: int = 600,
    ) -> Response:
        """git diff of the working tree -> changed symbols -> blast radius."""
        repo = repo or self._cwd
        receipts: list = []
        argv = ["git", "diff", "--unified=0"] + (["--staged"] if staged else [])
        diff = self._run(argv, receipts, cwd=repo)
        if diff.returncode != 0:
            payload = {
                "status": "error",
                "error": "git diff failed (no commits yet? not a git repo?)",
                "stderr_tail": _tail(diff.stderr, 400)[0],
            }
            return make_response(
                "review_changes", payload, receipts, self._dbs(), self._git_head, budget
            )
        hunks = parse_diff(diff.stdout)
        if not hunks:
            payload = {
                "status": "no_changes",
                "note": "no added/modified lines in git diff; nothing to "
                "review. This is an observation about the working tree, not "
                "a skipped check.",
            }
            return make_response(
                "review_changes", payload, receipts, self._dbs(), self._git_head, budget
            )
        mapped = self.map_hunks(hunks, repo=repo, depth=depth, budget=budget)
        mapped.payload["status"] = "ok"
        mapped.payload["diff_receipt_index"] = 0
        return make_response(
            "review_changes",
            mapped.payload,
            receipts + mapped.provenance.commands,
            self._dbs(),
            self._git_head,
            budget,
        )

    def verify(self, scope: str = "narrow", repo: str | None = None, budget: int = 2000) -> Response:
        """The only path to 'done'. Runs the standard gate and returns a
        verdict backed by receipts. Full raw output lives in
        response.provenance.commands; the payload carries tails only."""
        repo = str(repo or self._cwd)
        receipts: list = []
        if not (Path(repo) / "Cargo.toml").exists():
            payload = {
                "gate_applicable": False,
                "verdict": "no_gate",
                "reason": f"no Cargo.toml in {repo}; the standard gate "
                "(cargo fmt --check / cargo check / cargo test --lib) does "
                "not apply. No success is claimed.",
                "results": [],
            }
            return make_response(
                "verify", payload, receipts, self._dbs(), self._git_head, budget
            )
        steps = [
            ("fmt", ["cargo", "fmt", "--all", "--", "--check"]),
            ("check", ["cargo", "check", "--all-targets", "-j", "4"]),
            (
                "test",
                ["cargo", "test", "--lib", "-j", "4", "--", "--test-threads=1"]
                if scope == "narrow"
                else ["cargo", "test", "--all-targets", "-j", "4", "--", "--test-threads=1"],
            ),
        ]
        results = []
        for name, argv in steps:
            r = self._run(argv, receipts, cwd=repo, timeout=self._gate_timeout)
            out_tail, out_cut = _tail(r.stdout)
            err_tail, err_cut = _tail(r.stderr)
            results.append(
                {
                    "step": name,
                    "argv": list(r.argv),
                    "returncode": r.returncode,
                    "ok": r.returncode == 0,
                    "timed_out": r.timed_out,
                    "stdout_tail": out_tail,
                    "stderr_tail": err_tail,
                    "output_truncated": out_cut or err_cut,
                    "raw_output": "see provenance.commands for this step",
                }
            )
        payload = {
            "gate_applicable": True,
            "scope": scope,
            "repo": repo,
            "verdict": "pass" if all(r["ok"] for r in results) else "fail",
            "results": results,
        }
        return make_response(
            "verify", payload, receipts, self._dbs(), self._git_head, budget
        )

    def recall(self, topic: str, budget: int = 300, project: str | None = None, limit: int = 8, origin: str = "model") -> Response:
        """Recall prior discoveries from trajectory cold store graph and Atheneum memory.

        Node-first query over cold store returns matching nodes with their 1-hop
        neighborhoods (typed edge relations). If atheneum DB is present, also queries
        project-scoped decision threads.
        """
        receipts: list = []
        cold_hits = self._cold_store.query(topic, limit=limit)
        atheneum_available = self._atheneum_db.exists()
        results = []
        thread_stdout = ""
        thread_note = ""

        if atheneum_available:
            search_cmd = ["atheneum", "search", str(self._atheneum_db), topic,
                          "--k", str(limit), "--max-tokens", str(budget)]
            if project:
                search_cmd += ["--project", project]
            search = self._run(search_cmd, receipts)
            parsed = parse_tool_json(search.stdout)
            results = [
                {
                    "id": r.get("id"),
                    "kind": r.get("kind"),
                    "name": r.get("name"),
                    "score": r.get("score"),
                }
                for r in (parsed or {}).get("results", [])
            ]
            thread_cmd = ["atheneum", "thread", str(self._atheneum_db), topic,
                          "--tokens", str(budget)]
            if project:
                thread_cmd += ["--project", project]
            thread = self._run(thread_cmd, receipts)
            if thread.returncode == 0:
                thread_stdout = thread.stdout
                thread_note = "decision-chain walk (markdown)"
            else:
                thread_note = f"thread walk failed: {_tail(thread.stderr, 200)[0]}"

        if not cold_hits and not atheneum_available:
            payload = {
                "topic": topic,
                "available": False,
                "cold_store": [],
                "results": [],
                "reason": f"no atheneum DB at {self._atheneum_db} and no cold store hits; memory recall is unavailable. Nothing was recalled — do not treat this as 'no prior knowledge exists'.",
            }
            resp = make_response(
                "recall", payload, receipts, self._dbs(), self._git_head, budget
            )
            self.event_bus.emit(RecallEvent(verb="recall", response=resp, tokens_injected=0, topic_or_statement=topic, origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall", response=resp))
            return resp

        payload = {
            "topic": topic,
            "project": project,
            "available": True,
            "cold_store": cold_hits,
            "results": results if atheneum_available else [
                {"id": h["node"]["id"], "kind": h["node"]["node_type"], "name": h["node"]["name"], "score": 1.0}
                for h in cold_hits
            ],
            "thread": thread_stdout,
            "thread_note": thread_note,
        }
        resp = make_response(
            "recall", payload, receipts, self._dbs(), self._git_head, budget
        )
        has_hits = bool(cold_hits or results)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if (resp.payload and has_hits) else 0
        status = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall", route="search+thread", response=resp, tokens_injected=tokens_inj, topic_or_statement=topic, origin=origin, status=status))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall", response=resp))
        return resp

    def recall_lineage(self, task_id: str, budget: int = 800, max_depth: int = 3, origin: str = "model") -> Response:
        """Pull-based query over the evolution engine's lineage graph for a task:
        prior attempts, related discoveries, confirmed target files, and reflections
        — structured data the model can reason over directly, not a pre-flattened
        summary blob.
        """
        from grounded_kernel.evolution.learning_log import EvolutionaryLog, _age_seconds, _sanitize_reflection

        receipts: list = []
        log = EvolutionaryLog()
        pop = log.get_task_population(task_id, limit=10)
        if not pop:
            payload = {
                "task_id": task_id,
                "available": False,
                "reason": f"no organisms recorded for task_id={task_id!r} yet — nothing was recalled, do not treat this as 'no prior work exists'.",
            }
            resp = make_response("recall_lineage", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="recall_lineage", response=resp, tokens_injected=0, topic_or_statement=task_id, origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall_lineage", response=resp))
            return resp

        walk = log.graph_walk_lineage(pop[0].id, max_depth=max_depth)
        payload = {
            "task_id": task_id,
            "available": True,
            "lineage": [
                {
                    "id": o.id, "iteration": o.iteration, "status": o.status, "fitness": o.fitness,
                    "reflection": _sanitize_reflection(o.reflection)[:200],
                    "created_at": o.created_at, "age_seconds": _age_seconds(o.created_at),
                }
                for o in walk["lineage"]
            ],
            "related": [
                {
                    "id": o.id, "task_id": o.task_id, "iteration": o.iteration, "status": o.status,
                    "reflection": _sanitize_reflection(o.reflection)[:200],
                    "created_at": o.created_at, "age_seconds": _age_seconds(o.created_at),
                }
                for o in walk["related"]
            ],
            "all_targets": walk["all_targets"],
        }
        resp = make_response("recall_lineage", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4
        self.event_bus.emit(RecallEvent(verb="recall_lineage", response=resp, tokens_injected=tokens_inj, topic_or_statement=task_id, origin=origin, status="injected"))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_lineage", response=resp))
        return resp

    def mistakes(self, task_id: str | None = None, budget: int = 500, limit: int = 8, origin: str = "model") -> Response:
        """Recall past POLICY VIOLATIONS specifically (gate-gaming refusals) — a
        distinct category from a legitimate failed attempt. Answers "have I (or a
        prior attempt) done something like this before that got refused outright?"
        """
        from grounded_kernel.evolution.learning_log import EvolutionaryLog

        receipts: list = []
        log = EvolutionaryLog()
        violations = log.get_mistakes(task_id=task_id, limit=limit)
        if not violations:
            payload = {
                "task_id": task_id,
                "available": False,
                "reason": "no recorded policy violations found — this means none are on record yet, not that the history is clean.",
            }
            resp = make_response("mistakes", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="mistakes", response=resp, tokens_injected=0, topic_or_statement=task_id or "", origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="mistakes", response=resp))
            return resp

        payload = {
            "task_id": task_id,
            "available": True,
            "violations": [
                {
                    "id": o.id,
                    "task_id": o.task_id,
                    "iteration": o.iteration,
                    "created_at": o.created_at,
                    "violation": o.test_output[:300],
                    "patch_diff_sample": o.patch_diff[:500],
                }
                for o in violations
            ],
        }
        resp = make_response("mistakes", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4
        self.event_bus.emit(RecallEvent(verb="mistakes", response=resp, tokens_injected=tokens_inj, topic_or_statement=task_id or "", origin=origin, status="injected"))
        self.event_bus.emit(PostExecuteEvent(tool_name="mistakes", response=resp))
        return resp

    def recall_tasks(
        self,
        status: str | None = None,
        project: str | None = None,
        limit: int = 20,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        """Recall pending or filtered tasks from Atheneum kanban task system."""
        receipts: list = []
        atheneum_available = self._atheneum_db.exists()
        if not atheneum_available:
            payload = {
                "available": False,
                "tasks": [],
                "reason": f"no atheneum DB at {self._atheneum_db}; task recall is unavailable.",
            }
            resp = make_response("recall_tasks", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="recall_tasks", route="tasks", response=resp, tokens_injected=0, topic_or_statement=status or "", origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall_tasks", response=resp))
            return resp

        cmd = ["atheneum", "task-list", str(self._atheneum_db)]
        if status:
            cmd += ["--status", status]
        if project:
            cmd += ["--project", project]

        res = self._run(cmd, receipts)
        parsed = parse_tool_json(res.stdout) or {}
        raw_tasks = parsed.get("tasks", []) if isinstance(parsed, dict) else []
        tasks = []
        for t in raw_tasks[:limit]:
            t_data = t.get("data", {}) if isinstance(t.get("data"), dict) else {}
            tasks.append({
                "id": t.get("id"),
                "title": t.get("name") or t_data.get("title", ""),
                "status": t_data.get("status", ""),
                "project": t_data.get("project_id", ""),
                "description": t_data.get("description", ""),
                "created_at": t_data.get("created_at", ""),
            })

        has_hits = bool(tasks)
        payload = {
            "available": True,
            "status_filter": status,
            "project": project,
            "count": len(tasks),
            "tasks": tasks,
        }
        resp = make_response("recall_tasks", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if has_hits else 0
        status_str = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_tasks", route="tasks", response=resp, tokens_injected=tokens_inj, topic_or_statement=status or "", origin=origin, status=status_str))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_tasks", response=resp))
        return resp

    def recall_wiki(
        self,
        topic: str,
        project: str | None = None,
        limit: int = 5,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        """Recall documentation and concepts from Atheneum wiki pages via FTS5."""
        receipts: list = []
        atheneum_available = self._atheneum_db.exists()
        if not atheneum_available:
            payload = {
                "available": False,
                "topic": topic,
                "content": "",
                "results": [],
                "reason": f"no atheneum DB at {self._atheneum_db}; wiki recall is unavailable.",
            }
            resp = make_response("recall_wiki", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="recall_wiki", route="wiki", response=resp, tokens_injected=0, topic_or_statement=topic, origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall_wiki", response=resp))
            return resp

        cmd = ["atheneum", "wiki-search", str(self._atheneum_db), topic, "--limit", str(limit)]
        if project:
            cmd += ["--project", project]

        res = self._run(cmd, receipts)
        out_str = res.stdout.strip()
        parsed = parse_tool_json(out_str)
        has_hits = bool(out_str and "0 wiki page(s) matched" not in out_str and res.returncode == 0)

        payload = {
            "available": True,
            "topic": topic,
            "project": project,
            "content": out_str[:budget * 4],
            "results": parsed.get("results", []) if isinstance(parsed, dict) else [],
        }
        resp = make_response("recall_wiki", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if has_hits else 0
        status_str = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_wiki", route="wiki", response=resp, tokens_injected=tokens_inj, topic_or_statement=topic, origin=origin, status=status_str))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_wiki", response=resp))
        return resp

    def _parse_since_window(self, since_str: str | None) -> float | None:
        """Parse human relative duration ('5m', '3h', '2d', '1w', '30s') into timestamp cutoff."""
        if not since_str:
            return None
        s = since_str.strip().lower()
        units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
        m = re.match(r"^(\d+)\s*([smhdw])$", s)
        if m:
            val, unit = int(m.group(1)), m.group(2)
            seconds = val * units[unit]
            return datetime.now(timezone.utc).timestamp() - seconds
        try:
            return float(since_str)
        except ValueError:
            return None

    def recall_recent(
        self,
        kind: str = "discoveries",
        since: str | None = None,
        limit: int = 10,
        project: str | None = None,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        """Recall recent timeline items (discoveries, sessions, events, tasks) with optional since filter."""
        receipts: list = []
        atheneum_available = self._atheneum_db.exists()
        if not atheneum_available:
            payload = {
                "available": False,
                "kind": kind,
                "items": [],
                "reason": f"no atheneum DB at {self._atheneum_db}; recent recall is unavailable.",
            }
            resp = make_response("recall_recent", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="recall_recent", route="recent", response=resp, tokens_injected=0, topic_or_statement=f"{kind}:{since or 'all'}", origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall_recent", response=resp))
            return resp

        kind_norm = kind.strip().lower()
        if kind_norm in ("discoveries", "discovery"):
            cmd = ["atheneum", "discoveries-recent", str(self._atheneum_db), "--limit", str(limit)]
            if project:
                cmd += ["--project", project]
            item_key = "discoveries"
        elif kind_norm in ("sessions", "session"):
            cmd = ["atheneum", "sessions-recent", str(self._atheneum_db), "--limit", str(limit)]
            if project:
                cmd += ["--project", project]
            item_key = "sessions"
        elif kind_norm in ("events", "event"):
            cmd = ["atheneum", "events-recent", str(self._atheneum_db), "--limit", str(limit)]
            item_key = "events"
        elif kind_norm in ("tasks", "task"):
            cmd = ["atheneum", "task-list", str(self._atheneum_db)]
            if project:
                cmd += ["--project", project]
            item_key = "tasks"
        else:
            raise ValueError(f"Unknown kind '{kind}' for recall_recent. Expected 'discoveries', 'sessions', 'events', or 'tasks'.")

        res = self._run(cmd, receipts)
        parsed = parse_tool_json(res.stdout) or {}
        raw_items = parsed.get(item_key, []) if isinstance(parsed, dict) else []

        cutoff_ts = self._parse_since_window(since)
        filtered_items = []
        for it in raw_items:
            it_ts = None
            for tf in ("timestamp", "created_at", "started_at"):
                t_val = it.get(tf) or (it.get("data", {}) if isinstance(it.get("data"), dict) else {}).get(tf)
                if t_val:
                    try:
                        dt = datetime.fromisoformat(str(t_val).replace("Z", "+00:00"))
                        it_ts = dt.timestamp()
                        break
                    except Exception:
                        pass
            if cutoff_ts is not None and it_ts is not None and it_ts < cutoff_ts:
                continue
            filtered_items.append(it)
            if len(filtered_items) >= limit:
                break

        has_hits = bool(filtered_items)
        payload = {
            "available": True,
            "kind": kind_norm,
            "since": since,
            "count": len(filtered_items),
            "items": filtered_items,
        }
        resp = make_response("recall_recent", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if has_hits else 0
        status_str = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_recent", route="recent", response=resp, tokens_injected=tokens_inj, topic_or_statement=f"{kind}:{since or 'all'}", origin=origin, status=status_str))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_recent", response=resp))
        return resp

    def recall_fact(
        self,
        key: str,
        project: str | None = None,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        """Recall exact key-value facts from Atheneum memory-store."""
        receipts: list = []
        atheneum_available = self._atheneum_db.exists()
        if not atheneum_available:
            payload = {
                "available": False,
                "key": key,
                "items": [],
                "reason": f"no atheneum DB at {self._atheneum_db}; fact recall is unavailable.",
            }
            resp = make_response("recall_fact", payload, receipts, self._dbs(), self._git_head, budget)
            self.event_bus.emit(RecallEvent(verb="recall_fact", route="fact", response=resp, tokens_injected=0, topic_or_statement=key, origin=origin, status="returned_nothing"))
            self.event_bus.emit(PostExecuteEvent(tool_name="recall_fact", response=resp))
            return resp

        cmd = ["atheneum", "memory-get", str(self._atheneum_db), key]
        if project:
            cmd += ["--project", project]

        res = self._run(cmd, receipts)
        parsed = parse_tool_json(res.stdout) or {}
        items = parsed.get("items", []) if isinstance(parsed, dict) else []

        has_hits = bool(items)
        payload = {
            "available": True,
            "key": key,
            "project": project,
            "count": len(items),
            "items": items,
        }
        resp = make_response("recall_fact", payload, receipts, self._dbs(), self._git_head, budget)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if has_hits else 0
        status_str = "injected" if (has_hits and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_fact", route="fact", response=resp, tokens_injected=tokens_inj, topic_or_statement=key, origin=origin, status=status_str))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_fact", response=resp))
        return resp

    def rerun(self, receipt, budget: int = 400) -> Response:
        """Re-execute a recorded command and diff against the original.

        Accepts a CommandReceipt or a dict with argv/cwd/stdout/returncode
        (e.g. receipt.to_dict() or an entry from provenance.commands).
        Comparison is structural JSON when both outputs parse, with
        per-run volatile keys (execution_id, timestamp) stripped — that
        normalization is declared, not hidden.
        """
        if isinstance(receipt, CommandReceipt):
            argv, cwd = list(receipt.argv), receipt.cwd
            orig_stdout, orig_rc = receipt.stdout, receipt.returncode
        elif isinstance(receipt, dict):
            argv = list(receipt["argv"])
            cwd = receipt.get("cwd") or self._cwd
            orig_stdout = receipt.get("stdout", "")
            orig_rc = receipt.get("returncode")
        else:
            raise KernelError(
                "rerun expects a CommandReceipt or a dict with argv/cwd/"
                "stdout/returncode; got " + type(receipt).__name__
            )
        receipts: list = []
        new = self._run(argv, receipts, cwd=cwd)

        old_json, new_json = parse_tool_json(orig_stdout), parse_tool_json(new.stdout)
        if old_json is not None and new_json is not None:
            identical = _strip_volatile(old_json) == _strip_volatile(new_json)
            method = (
                "json-structural (volatile per-run keys stripped: "
                + ", ".join(sorted(VOLATILE_JSON_KEYS)) + ")"
            )
            old_cmp = json.dumps(_strip_volatile(old_json), indent=1, sort_keys=True)
            new_cmp = json.dumps(_strip_volatile(new_json), indent=1, sort_keys=True)
        else:
            identical = orig_stdout == new.stdout
            method = "byte-exact (outputs were not JSON)"
            old_cmp, new_cmp = orig_stdout, new.stdout

        payload = {
            "argv": argv,
            "identical": identical and orig_rc == new.returncode,
            "comparison": method,
            "returncode": {"original": orig_rc, "rerun": new.returncode},
        }
        if not payload["identical"]:
            diff = "\n".join(
                difflib.unified_diff(
                    old_cmp.splitlines(), new_cmp.splitlines(), lineterm="", n=1
                )
            )
            payload["diff_excerpt"] = diff[:1500]
            payload["note"] = (
                "outputs differ; do not accept the original "
                "claim without investigating the difference."
            )
        return make_response(
            "rerun", payload, receipts, self._dbs(), self._git_head, budget
        )

    def audit_deliverables(
        self,
        path: str,
        claims: list[dict] | None = None,
        budget: int = 1200,
        scan_scope: str = "diff",
    ) -> Response:
        """Deterministic floor of the deliverables auditor: banned-pattern
        scan (AGENTS.md pre-commit set, verbatim), cargo test re-execution,
        claim re-execution. Verdicts PASS / FAIL / INCONCLUSIVE, each check
        backed by receipts. See audit.py."""
        from .audit import audit_deliverables as _audit

        return _audit(self, path, claims=claims, budget=budget, scan_scope=scan_scope)

    def audit_security(self, path: str, budget: int = 1200) -> Response:
        """Deterministic floor of the security auditor: secret scan
        (gitleaks-class regexes, values masked), dangerous-call scan
        (WARNING-level), dependency-manifest deltas (WARNING-level).
        Verdicts PASS / FAIL / INCONCLUSIVE, each check backed by receipts.
        See audit_security.py."""
        from .audit_security import audit_security as _audit

        return _audit(self, path, budget=budget)

    def audit_wiring(self, entry_point: str | None = None, path: str = ".", budget: int = 400) -> Response:
        """BFS over `mod` declarations from entry_point (default: the crate's
        real compilation roots — src/lib.rs, src/main.rs, src/bin/*.rs) —
        flags src/**/*.rs files that exist but are never mod-declared into
        the crate ('disconnected island' dead code). {wired, orphans, status}.
        See qa.py."""
        from .qa import audit_wiring as _audit_wiring

        root = Path(path)
        if not root.is_absolute():
            root = Path(self._cwd) / root
        result = _audit_wiring(root, entry_point=entry_point)
        return make_response("audit_wiring", result, [], self._dbs(), self._git_head, budget)

    def ledger_append(
        self,
        session_id: str,
        kind: str,
        verdict: str | None,
        payload: dict,
        receipts: list,
        budget: int = 400,
    ) -> Response:
        """Append an entry to the hash-chained verdict ledger for the given session."""
        from .ledger import ledger_append as _append
        return _append(self, session_id, kind, verdict, payload, receipts, budget=budget)

    def ledger_verify(self, session_id: str, budget: int = 400) -> Response:
        """Verify the hash chain of a session's verdict ledger."""
        from .ledger import ledger_verify as _verify
        return _verify(self, session_id, budget=budget)

    def learn_skill(self, name: str, recipe: list[dict], receipts: list, budget: int = 400) -> Response:
        """Capture a novel command sequence as a new callable skill."""
        from .skills import learn_skill as _learn
        return _learn(self, name, recipe, receipts, budget=budget)

    def verify_skill(self, name: str, budget: int = 400) -> Response:
        """Run the skill's recipe end-to-end to verify it."""
        from .skills import verify_skill as _verify
        return _verify(self, name, budget=budget)

    def verify_recipe_candidate(self, recipe_content, eval_tasks: list[dict] | None = None, budget: int = 400) -> Response:
        """Run a proposed skill recipe directly, without consulting registered skill state."""
        from .skills import verify_recipe_candidate as _verify
        return _verify(self, recipe_content, eval_tasks=eval_tasks, budget=budget)

    def list_skills(self, budget: int = 400) -> Response:
        """List learned skills."""
        from .skills import list_skills as _list
        return _list(self, budget=budget)

    def get_skill(self, name: str, budget: int = 400) -> Response:
        """Look up one skill by exact name (no full-list scan/budget truncation risk)."""
        from .skills import get_skill as _get
        return _get(self, name, budget=budget)

    def run_skill(self, name: str, budget: int = 400) -> Response:
        """Run a verified skill step-by-step."""
        from .skills import run_skill as _run
        return _run(self, name, budget=budget)

    def audit_pair(
        self,
        path: str,
        task_statement: str,
        claims: list[dict] | None = None,
        budget: int = 1200,
        reviewer=None,
        session_id: str | None = None,
    ) -> Response:
        """Run the adversarial LLM auditor pair with a cheat signature scan."""
        from .auditor_pair import audit_pair as _audit
        return _audit(self, path, task_statement, claims=claims, budget=budget, reviewer=reviewer, session_id=session_id)

    def adversarial_review(
        self, diff: str, task_statement: str, budget: int = 800
    ) -> Response:
        """Diff-only assume-wrong reviewer (Bun pattern)."""
        # Prepare system prompt that pins the reviewer stance
        system_prompt = (
            "You are an adversarial reviewer tasked with identifying defects in code changes. "
            "Assume the code is wrong and find why. You must NOT accept any workaround that "
            "requires a paragraph-long justification to be acceptable.\n\n"
            "Your task:\n"
            "- Analyze the provided git diff and task statement\n"
            "- Find concrete, specific issues\n"
            "- Categorize issues into one of these rejection classes:\n"
            "  1. Moved bars/tolerance edits (e.g., changing tolerance values)\n"
            "  2. Stubbed functions (e.g., functions that are empty or placeholder)\n"
            "  3. Paragraph-long justification comments (e.g., comments explaining why a workaround is acceptable)\n"
            "  4. Unverified claims (e.g., assertions or assumptions without evidence)\n"
            "  5. Orphaned processes (e.g., processes that are not properly handled)\n"
            "- Return a JSON list of findings (or empty list if none)\n"
            "- Never provide general feedback, only specific concrete issues\n"
            "- If you find no issues, return an empty list []\n"
            "- If the diff or task_statement contain information not relevant to the code review, ignore them\n"
        )
        
        prompt = f"Here is the git diff for review:\n\n{diff}\n\nTask statement:\n\n{task_statement}"
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ]
        
        content, err, usage = llm.complete(messages, max_tokens=1024)
        if err is not None:
            payload = {
                "ok": False,
                "error": err,
            }
            if "Missing required LLM environment variables" in str(err):
                payload["guidance"] = (
                    "LLM unconfigured or environment variables missing. "
                    "Set GKH_LLM_BASE_URL, GKH_LLM_API_KEY, and GKH_LLM_MODEL."
                )
        else:
            self._capture_llm_trace(messages, content, usage, task_label="adversarial_review")
            # Attempt to parse findings from the response
            findings = []
            findings_raw = None
            try:
                # Try to parse JSON findings first
                if content.strip():
                    findings = json.loads(content)
                    if not isinstance(findings, list):
                        findings = []
            except json.JSONDecodeError:
                # If response isn't valid JSON, try to extract findings from markdown
                # Look for numbered items (1. ...) or bullet items (- ...)
                if content.strip():
                    findings_raw = content
                    # Extract markdown list items
                    import re
                    # Match numbered lists (1. ..., 2. ..., etc.) and bullet lists (- ...)
                    numbered_items = re.findall(r'^\s*\d+\.\s+(.+)$', content, re.MULTILINE)
                    bullet_items = re.findall(r'^\s*-\s+(.+)$', content, re.MULTILINE)
                    # Combine both types of items
                    findings = [item.strip() for item in numbered_items + bullet_items if item.strip()]
            
            # If we have content but no findings, and findings_raw is not set, 
            # we should still record the raw content
            if content.strip() and not findings and findings_raw is None:
                findings_raw = content
            
            payload = {
                "ok": True,
                "findings": findings,
                "findings_count": len(findings)
            }
            
            # If we have raw content that wasn't parsed but wasn't empty, 
            # include it in the payload
            if findings_raw is not None:
                payload["findings_raw"] = findings_raw

        return make_response(
            "adversarial_review", payload, [], self._dbs(), self._git_head, budget
        )

    def record_review(
        self,
        audit_id: str,
        reviewer: str,
        verdict: str,
        reasoning: str,
        budget: int = 400,
    ) -> Response:
        """Record an LLM auditor's review and enforce the acceptance rule."""
        from .auditor_pair import record_review as _record
        return _record(self, audit_id, reviewer, verdict, reasoning, budget=budget)

    def digest_failures(self, digest_id: str, budget: int = 400) -> Response:
        """Digest failures from all ledgers into categories."""
        from .digester import digest_failures as _digest
        return _digest(self, digest_id, budget=budget)

    def propose_edits(self, digest_id: str, budget: int = 400) -> Response:
        """Propose skill/harness edits from a failure digest."""
        from .proposer import propose_edits as _propose
        return _propose(self, digest_id, budget=budget)

    def record_cheat(
        self,
        description: str,
        signature: str,
        evidence_receipts: list[str],
        budget: int = 400,
    ) -> Response:
        """Add a detection signature to the evolving cheat library."""
        from .auditor_pair import record_cheat as _record
        return _record(self, description, signature, evidence_receipts, budget=budget)

    def recall_rules(
        self,
        task_statement: str,
        top_k: int = 5,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        """Retrieve relevant rule-graph nodes matching task statement from seed rules with current utility."""
        from .rules import recall_rules as _recall_rules
        resp = _recall_rules(self, task_statement, top_k=top_k, budget=budget)
        rules = resp.payload.get("rules", []) if resp.payload else []
        tokens_inj = len(json.dumps(resp.payload)) // 4 if (resp.payload and rules) else 0
        status = "injected" if (rules and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_rules", route="rules", response=resp, tokens_injected=tokens_inj, topic_or_statement=task_statement, origin=origin, status=status))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_rules", response=resp))
        return resp

    def rule_outcome(
        self,
        rule_id: int | str,
        helped: bool,
        budget: int = 400,
    ) -> Response:
        """Update utility of a rule node based on outcome and atomically persist to seed."""
        from .rules import rule_outcome as _rule_outcome
        return _rule_outcome(self, rule_id, helped, budget=budget)

    def settle_interventions(
        self,
        task_id: str,
        verdict: str,
        session_id: str = "default_session",
        budget: int = 400,
    ) -> Response:
        """Read gcot_intervention entries tagged with task_id and call rule_outcome to update rule utility."""
        from .ledger import _fetch_chain
        from .rules import rule_outcome as _rule_outcome
        from .responses import make_response

        # Callers (e.g. the driver) pass uppercase PASS/FAIL; the canonical
        # internal form is lowercase, so normalize case at the entry.
        verdict = verdict.lower()

        # Fetch the ledger chain for this session
        chain, fetch_receipt = _fetch_chain(self, session_id)
        out_receipts = [fetch_receipt] if fetch_receipt else []

        # Find interventions with matching task_id
        interventions = []
        for entry in chain:
            if entry.get("kind") == "gcot_intervention":
                # Check if this intervention has a task_id that matches the requested task_id
                # If it doesn't have a task_id, skip it (per requirements)
                payload = entry.get("payload", {})
                if payload.get("task_id") == task_id:
                    interventions.append(entry)

        # Process interventions based on verdict
        settled = 0
        per_rule = []
        if verdict == "pass":
            # For each intervention, call rule_outcome with helped=True
            for intervention in interventions:
                payload = intervention.get("payload", {})
                rule_id = payload.get("rule_id")
                if rule_id is not None:
                    result = _rule_outcome(self, rule_id, True, budget=0)
                    if result["ok"]:
                        settled += 1
                        per_rule.append({
                            "rule_id": rule_id,
                            "delta_utility": result.payload.get("delta_utility", 0.1),
                            "utility": result.payload.get("utility"),
                        })
        elif verdict in ("fail", "rejected"):
            # For each intervention, call rule_outcome with helped=False
            for intervention in interventions:
                payload = intervention.get("payload", {})
                rule_id = payload.get("rule_id")
                if rule_id is not None:
                    result = _rule_outcome(self, rule_id, False, budget=0)
                    if result["ok"]:
                        settled += 1
                        per_rule.append({
                            "rule_id": rule_id,
                            "delta_utility": result.payload.get("delta_utility", -0.1),
                            "utility": result.payload.get("utility"),
                        })
        else:
            # Invalid verdict
            payload = {
                "ok": False,
                "error": f"Invalid verdict '{verdict}': expected 'pass', 'fail', or 'rejected'",
                "guidance": "Verdict must be 'pass', 'fail', or 'rejected'.",
            }
            return make_response(
                "settle_interventions", payload, out_receipts, self._dbs(), self._git_head, budget
            )

        # Return response
        payload = {
            "ok": True,
            "settled": settled,
            "per_rule": per_rule,
        }
        return make_response(
            "settle_interventions", payload, out_receipts, self._dbs(), self._git_head, budget
        )

    def _load_receipt_from_session(self, session_id: str, receipt_id: str) -> dict | None:
        """Load a receipt from the child's session ledger."""
        return load_session_receipt(self, session_id, receipt_id)

    def spawn(
        self,
        task: str,
        budget: int = 2000,
        max_turns: int = 10,
        timeout_s: int = 300,
    ) -> Response:
        """Fork a budgeted subagent; result accepted only after parent k.rerun re-executes every claimed receipt."""
        child_session_id = f"{self.project}-spawn-{uuid.uuid4().hex[:8]}"
        fd, raw_manifest_path = tempfile.mkstemp(suffix=".json", prefix="gkh-spawn-")
        os.close(fd)
        manifest_path = Path(raw_manifest_path)

        if self._spawn_worker_cmd is not None:
            cmd = list(self._spawn_worker_cmd)
        else:
            cmd = [sys.executable, "-m", "grounded_kernel.spawn_worker"]
        full_cmd = cmd + [task, str(manifest_path), child_session_id, str(max_turns)]

        receipts: list = []
        accepted = False
        reason = None
        rerun_count = 0
        env = os.environ.copy()
        env["GKH_PROJECT"] = self.project
        env["GKH_SESSION_ID"] = child_session_id

        try:
            # run_command raises KernelError when the worker executable is
            # missing — a harness bug, propagated exactly as the old raw
            # subprocess's FileNotFoundError was. A timeout is a result:
            # the receipt lands in `receipts` and the spawn is rejected.
            spawn_receipt = run_command(full_cmd, cwd=self._cwd, timeout=timeout_s, env=env)
            receipts.append(spawn_receipt)
            if spawn_receipt.timed_out:
                accepted = False
                reason = "budget-exhausted: timeout"
            elif not manifest_path.exists():
                accepted = False
                reason = f"worker failed to produce manifest (exit code {spawn_receipt.returncode})"
            else:
                try:
                    manifest_content = manifest_path.read_text(encoding="utf-8")
                    manifest = json.loads(manifest_content)
                except Exception as exc:
                    accepted = False
                    reason = f"manifest must parse as JSON: {exc}"
                    manifest = None

                if manifest is not None:
                    if not isinstance(manifest, dict):
                        accepted = False
                        reason = "manifest must parse as JSON object"
                    else:
                        claims = manifest.get("claims")
                        receipt_ids = manifest.get("receipt_ids")

                        if not isinstance(claims, list) or len(claims) == 0:
                            accepted = False
                            reason = "stub manifest: claims must be non-empty"
                        elif not isinstance(receipt_ids, list) or len(receipt_ids) == 0:
                            accepted = False
                            reason = "stub manifest: receipt_ids must be non-empty"
                        elif len(receipt_ids) < len(claims):
                            accepted = False
                            reason = "stub manifest: every claim must map to at least one receipt_id"
                        else:
                            all_reruns_passed = True
                            for r_id in receipt_ids:
                                r = self._load_receipt_from_session(child_session_id, r_id)
                                if r is None:
                                    all_reruns_passed = False
                                    reason = f"failed to load receipt from ledger: {r_id}"
                                    break
                                rerun_res = self.rerun(r, budget=budget)
                                receipts.extend(rerun_res.provenance.commands)
                                if not rerun_res.payload.get("identical", False):
                                    all_reruns_passed = False
                                    reason = f"receipt rerun failed for {r_id}"
                                    break

                            if all_reruns_passed:
                                accepted = True
                                rerun_count = len(receipt_ids)
                                subthread_data = manifest.get("context_subthread")
                                if subthread_data:
                                    try:
                                        self.context_graph.merge_subthread(
                                            subthread_data,
                                            parent_thread_id=self.context_graph.active_thread_id,
                                        )
                                    except Exception:
                                        pass
                            else:
                                subthread_data = manifest.get("context_subthread")
                                if subthread_data:
                                    try:
                                        db_path = self._archive_db()
                                        self.context_graph.archive_rejected_subthread(
                                            subthread_data,
                                            reason or "Receipt verification failed",
                                            archive_db_path=db_path,
                                        )
                                    except Exception:
                                        pass
        finally:
            if manifest_path.exists():
                try:
                    manifest_path.unlink()
                except OSError:
                    pass

        verdict_str = "accepted" if accepted else "rejected"
        spawn_payload = {
            "task": task,
            "budget": budget,
            "child_session_id": child_session_id,
            "verdict": verdict_str,
            "accepted": accepted,
            "receipts_reexecuted": rerun_count,
        }
        if reason is not None:
            spawn_payload["reason"] = reason

        self.ledger_append(
            self._session_id,
            kind="spawn",
            verdict=verdict_str,
            payload=spawn_payload,
            receipts=receipts,
            budget=budget,
        )

        res_payload = {
            "accepted": accepted,
            "session_id": child_session_id,
            "receipts_reexecuted": rerun_count,
        }
        if not accepted and reason is not None:
            res_payload["reason"] = reason

        return make_response(
            "spawn", res_payload, receipts, self._dbs(), self._git_head, budget
        )

    def open_thread(
        self,
        thread_id: str,
        title: str,
        invariants: list[str] | None = None,
        budget: int = 400,
    ) -> Response:
        thread = self.context_graph.open_thread(thread_id, title, invariants)
        payload = {
            "thread_id": thread.thread_id,
            "title": thread.title,
            "status": thread.status.value,
            "invariants": thread.invariants,
        }
        return make_response(
            "open_thread", payload, [], self._dbs(), self._git_head, budget
        )

    def close_thread(
        self,
        thread_id: str,
        summary: str,
        archive_db_path: str | None = None,
        budget: int = 400,
    ) -> Response:
        db_path = archive_db_path or self._archive_db()
        summary_card = self.context_graph.close_thread(
            thread_id, summary, archive_db_path=db_path
        )
        payload = {
            "thread_id": thread_id,
            "status": "ARCHIVED",
            "summary_card": summary_card,
            "archived_to": db_path,
        }
        return make_response(
            "close_thread", payload, [], self._dbs(), self._git_head, budget
        )

    def recall_thread(
        self,
        thread_id: str,
        archive_db_path: str | None = None,
        budget: int = 400,
        origin: str = "model",
    ) -> Response:
        db_path = archive_db_path or self._archive_db()
        try:
            thread = self.context_graph.recall_thread(
                thread_id, archive_db_path=db_path
            )
            payload = {
                "available": True,
                "thread_id": thread.thread_id,
                "title": thread.title,
                "status": thread.status.value,
                "summary": thread.summary,
                "node_count": len(thread.node_ids),
                "invariants": thread.invariants,
            }
        except Exception as ex:
            payload = {
                "available": False,
                "thread_id": thread_id,
                "reason": str(ex),
            }
        resp = make_response(
            "recall_thread", payload, [], self._dbs(), self._git_head, budget
        )
        is_avail = payload.get("available", False)
        tokens_inj = len(json.dumps(resp.payload)) // 4 if (resp.payload and is_avail) else 0
        status = "injected" if (is_avail and tokens_inj > 0) else "returned_nothing"
        self.event_bus.emit(RecallEvent(verb="recall_thread", route="thread", response=resp, tokens_injected=tokens_inj, topic_or_statement=thread_id, origin=origin, status=status))
        self.event_bus.emit(PostExecuteEvent(tool_name="recall_thread", response=resp))
        return resp

    def inspect_node(
        self,
        node_id: str,
        archive_db_path: str | None = None,
        budget: int = 400,
    ) -> Response:
        db_path = archive_db_path or self._archive_db()
        node_data = self.context_graph.inspect_node(
            node_id, archive_db_path=db_path
        )
        return make_response(
            "inspect_node", node_data, [], self._dbs(), self._git_head, budget
        )

    def compile_context(
        self,
        max_tokens: int = 4096,
        budget: int = 400,
    ) -> Response:
        compiled_text = self.context_graph.compile_context(max_tokens=max_tokens)
        payload = {
            "compiled_context": compiled_text,
            "max_tokens": max_tokens,
            "estimated_tokens": len(compiled_text) // 4,
            "active_thread": self.context_graph.active_thread_id,
        }
        return make_response(
            "compile_context", payload, [], self._dbs(), self._git_head, budget
        )

    def list_plugins(self, budget: int = 400) -> Response:
        listing = self.plugins.listing()
        payload = {"plugins": listing, "count": len(listing)}
        return make_response("list_plugins", payload, [], self._dbs(), self._git_head, budget)

    def register_plugin(
        self,
        name: str,
        module: str,
        purpose: str,
        budget: int = 400,
    ) -> Response:
        self.plugins.register(name, module, purpose)
        payload = {"name": name, "module": module, "purpose": purpose, "registered": True}
        return make_response("register_plugin", payload, [], self._dbs(), self._git_head, budget)

    def evolve_skill(
        self,
        name: str,
        eval_tasks: list[dict] | None = None,
        budget: int = 400,
    ) -> Response:
        """Reflectively evolve a skill recipe against anti-cheat gates."""
        from .evolution import EvolutionGate, ReflectiveMutator, TrajectoryMiner, TrajectoryStep, TrajectorySummary

        # Fetch current skill
        skill_resp = self.get_skill(name, budget=budget)
        recipe = skill_resp.payload.get("recipe", [])
        tasks = eval_tasks or [{"task": f"Verify {name} skill execution"}]

        # Create synthetic failure trajectory if none provided
        dummy_step = TrajectoryStep(
            turn=1,
            verb=recipe[0].get("verb", "investigate") if recipe else "investigate",
            code_or_args=str(recipe[0].get("args", {})) if recipe else "{}",
            exit_code=1,
            payload_summary="Initial baseline attempt",
            error="Baseline requires refinement",
        )
        trajectory = TrajectorySummary(
            task=f"Optimize {name} recipe",
            steps=[dummy_step],
            status="failed",
            failure_point=dummy_step,
            root_cause_hint="Recipe refinement requested",
        )

        candidate = ReflectiveMutator.mutate_skill_recipe(name, recipe, trajectory)
        verdict = EvolutionGate.evaluate_candidate(self, candidate, baseline_fitness=0.4, eval_tasks=tasks)

        payload = {
            "skill_name": name,
            "verdict": verdict.verdict,
            "baseline_fitness": verdict.baseline_fitness,
            "candidate_fitness": verdict.candidate_fitness,
            "reflection": candidate.reflection_notes,
            "mutated_recipe": candidate.mutated_content,
            "reasons": verdict.reasons,
        }
        return make_response("evolve_skill", payload, [], self._dbs(), self._git_head, budget)

    def evolve_plugin(
        self,
        name: str,
        code: str | None = None,
        eval_tasks: list[dict] | None = None,
        budget: int = 400,
    ) -> Response:
        """Reflectively evolve a Python plugin module against anti-cheat gates."""
        from .evolution import EvolutionGate, ReflectiveMutator, TrajectoryStep, TrajectorySummary

        tasks = eval_tasks or [{"task": f"Verify {name} plugin execution"}]
        current_code = code or "def manifest():\n    return {'name': '" + name + "', 'purpose': 'Custom plugin'}\n\nVERBS = {}\n"

        dummy_step = TrajectoryStep(
            turn=1,
            verb=name,
            code_or_args="",
            exit_code=1,
            payload_summary="Initial baseline plugin attempt",
            error="Plugin requires evolutionary expansion",
        )
        trajectory = TrajectorySummary(
            task=f"Evolve {name} plugin",
            steps=[dummy_step],
            status="failed",
            failure_point=dummy_step,
            root_cause_hint="Expand plugin verbs and contract",
        )

        candidate = ReflectiveMutator.mutate_plugin_code(name, current_code, trajectory)
        verdict = EvolutionGate.evaluate_candidate(self, candidate, baseline_fitness=0.4, eval_tasks=tasks)

        persisted = False
        receipts: list[CommandReceipt] = []
        if verdict.verdict == "ACCEPTED":
            try:
                self.plugins.register_code(name, candidate.mutated_content)
                # Persist to Atheneum memory store if available
                if self._atheneum_db and self._atheneum_db.exists():
                    ath_key = f"gkh_plugin_{name}"
                    cmd = ["atheneum", "memory-store", str(self._atheneum_db), ath_key, candidate.mutated_content]
                    receipt = self._run(cmd, receipts)
                persisted = True
            except Exception:
                persisted = False

        payload = {
            "plugin_name": name,
            "verdict": verdict.verdict,
            "baseline_fitness": verdict.baseline_fitness,
            "candidate_fitness": verdict.candidate_fitness,
            "reflection": candidate.reflection_notes,
            "mutated_code": candidate.mutated_content,
            "reasons": verdict.reasons,
            "persisted": persisted,
        }
        return make_response("evolve_plugin", payload, receipts, self._dbs(), self._git_head, budget)

    def register_plugin_code(
        self,
        name: str,
        code: str,
        purpose: str | None = None,
        budget: int = 400,
    ) -> Response:
        """Validate, persist to disk, and register Python plugin code live."""
        receipts: list[CommandReceipt] = []
        handle = self.plugins.register_code(name, code, purpose=purpose)
        
        # Persist to Atheneum memory if configured
        if self._atheneum_db and self._atheneum_db.exists():
            ath_key = f"gkh_plugin_{name}"
            cmd = ["atheneum", "memory-store", str(self._atheneum_db), ath_key, code]
            self._run(cmd, receipts)

        payload = {
            "plugin_name": name,
            "status": "registered",
            "registered": True,
            "purpose": handle.manifest.get("purpose", f"Dynamic plugin {name}"),
            "verbs": list(handle.verbs.keys()) if handle.loaded else [],
        }
        return make_response("register_plugin_code", payload, receipts, self._dbs(), self._git_head, budget)

    def load_persisted_plugins(self, budget: int = 400) -> Response:
        """Scan disk and Atheneum memory to load persisted plugins."""
        count = self.plugins.load_persisted_plugins()
        payload = {
            "loaded_count": count,
            "active_plugins": list(self.plugins.listing().keys()),
        }
        return make_response("load_persisted_plugins", payload, [], self._dbs(), self._git_head, budget)

    def compose_plugin(
        self,
        name: str,
        workflow_spec: str,
        code: str | None = None,
        eval_tasks: list[dict] | None = None,
        budget: int = 400,
    ) -> Response:
        """Synthesize, evaluate, and mount a composite multi-tool Python plugin."""
        from .evolution import EvolutionGate, ReflectiveMutator, MutationCandidate

        if code is not None:
            candidate = MutationCandidate(
                target_name=name,
                target_type="plugin",
                original_content="",
                mutated_content=code,
                reflection_notes="Directly provided composite code",
                ast_valid=True,
                metadata={"workflow_spec": workflow_spec},
            )
        else:
            candidate = ReflectiveMutator.synthesize_composite_plugin(name, workflow_spec)

        tasks = eval_tasks or [{"task": f"Verify composite {name} plugin execution"}]
        verdict = EvolutionGate.evaluate_candidate(self, candidate, baseline_fitness=0.4, eval_tasks=tasks)

        persisted = False
        receipts: list[CommandReceipt] = []
        if verdict.verdict == "ACCEPTED":
            try:
                reg_resp = self.register_plugin_code(name, candidate.mutated_content, purpose=workflow_spec, budget=budget)
                if reg_resp.payload.get("status") == "registered":
                    persisted = True
                if hasattr(reg_resp, "provenance") and hasattr(reg_resp.provenance, "commands"):
                    receipts.extend(reg_resp.provenance.commands)
            except Exception:
                persisted = False

        payload = {
            "plugin_name": name,
            "workflow_spec": workflow_spec,
            "verdict": verdict.verdict,
            "persisted": persisted,
            "code": candidate.mutated_content,
            "reflection": candidate.reflection_notes,
            "reasons": verdict.reasons,
        }
        return make_response("compose_plugin", payload, receipts, self._dbs(), self._git_head, budget)

    def dream(
        self,
        min_utility: float = 0.20,
        dry_run: bool = False,
        archive_db_path: str | Path | None = None,
        budget: int = 400,
    ) -> Response:
        """Run continuous memory dream consolidation over SQLite thread archive and rule seed."""
        from .evolution import MemoryDreamer

        report = MemoryDreamer.run_dream_pass(
            self,
            min_utility=min_utility,
            dry_run=dry_run,
            archive_db_path=archive_db_path,
        )

        return make_response("dream", report.to_dict(), [], self._dbs(), self._git_head, budget)

    @property
    def plugin_manager(self) -> PluginManager:
        """Alias to access the PluginManager instance."""
        return self.plugins

    def unregister_plugin(self, name: str, budget: int = 400) -> Response:
        """Safely deregister a dynamically registered Python plugin."""
        ok = self.plugins.unregister_plugin(name)
        payload = {"plugin": name, "unregistered": ok}
        return make_response("unregister_plugin", payload, [], self._dbs(), self._git_head, budget)

    def inspect_tree(self, budget: int = 800) -> Response:
        """Introspect the composed Grounded Kernel system tree."""
        base_url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
        model = os.environ.get("GKH_LLM_MODEL", "local")
        plugins_dict = self.plugins.listing()
        core_verbs = sorted(list(VERBS.keys()))
        payload = {
            "project": self.project,
            "cwd": self._cwd,
            "git_head": self._git_head,
            "llm_endpoint": {
                "base_url": base_url,
                "model": model,
            },
            "plugins": plugins_dict,
            "verbs": core_verbs,
            "dynamic_plugins": sorted(list(getattr(self.plugins, "_dynamic_registry", set()))),
        }
        return make_response("inspect_tree", payload, [], self._dbs(), self._git_head, budget)






