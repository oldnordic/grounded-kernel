"""Plugin layer: manifest-only at rest, verbs load on first invocation.

Per the spec's plugin-layer section (v0.3 shape):

- Manifest-only at rest. The manager advertises one line per registered
  plugin from a static registry — the plugin module is NOT imported until
  one of its verbs is actually invoked (skillforge lazy-router pattern).
  Until then the plugin costs the model nothing.
- Plugin contract: one Python module exposing ``manifest()`` (returns
  ``{"name": ..., "purpose": ...}``), a ``VERBS`` dict (verb name ->
  one-line usage line), and one module-level callable per verb with
  signature ``fn(ctx, ..., budget=...) -> Response``.
- Honesty inheritance. Plugin verbs receive a PluginContext whose
  ``respond()`` runs the same make_response / provenance / budget
  machinery as core verbs, and the dispatcher refuses to pass anything
  that is not a Response back to the caller — the same guard style as
  core: provenance-less output cannot leave the kernel.
- Quarantine, not deletion. A plugin whose verb raises or returns a
  malformed (non-Response) result is marked quarantined. Every subsequent
  call returns an honest error naming the quarantine and the original
  failure. Quarantine is a state, not a disappearance — patterns in
  quarantine are exactly where the next real skill is found.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import os
from pathlib import Path

from ..errors import KernelError, UnknownVerbError
from ..responses import Response, make_response

# Static registry: the at-rest advertisement. The module path listed here is
# imported lazily, on first verb invocation. The purpose line duplicates the
# module's manifest() on purpose, and the verbs map duplicates the module's
# VERBS dict verbatim (name -> usage line) — both duplications exist for the
# same reason: reading manifest()/VERBS live would require the import this
# registry exists to defer. Keep verbs in sync with the module by hand; a
# mismatch only affects advertising/flat-dispatch, never plugin behavior
# (the module's own VERBS dict is still the load-time source of truth).
_PLUGIN_REGISTRY = {
    "atheneum": {
        "module": "grounded_kernel.plugins.atheneum",
        "purpose": "atheneum memory graph: decision threads, task kanban, session digests",
        "verbs": {
            "thread": "thread(query, depth=3, budget=400) — walk a decision chain (caused_by/led_to), typed subgraphs",
            "tasks": "tasks(status=None, budget=300) — task kanban list, typed payloads",
            "task_done": "task_done(task_id, budget=200) — mark a task DONE",
            "digest": "digest(tokens=500, budget=400) — bounded session bootstrap digest",
        },
    },
    "envoy": {
        "module": "grounded_kernel.plugins.envoy",
        "purpose": "envoy coordination bus: messages, heartbeat, agent presence",
        "verbs": {
            "send_message": "send_message(to, text, budget=300) — POST /messages as a direct message",
            "messages": "messages(since=None, limit=50, budget=400) — poll this agent's inbox (GET /messages)",
            "heartbeat": "heartbeat(status=None, budget=200) — POST /heartbeat for this agent",
            "agents": "agents(budget=400) — list registered agents (GET /agents)",
        },
    },
    "context_manage": {
        "module": "grounded_kernel.plugins.context_manage",
        "purpose": "model-callable context management: inspect and manage context segment policy & state",
        "verbs": {
            "context_inspect": "context_inspect(session='default', budget=400) — typed, token-budgeted context segment listing with provenance receipts",
            "context_manage": "context_manage(action, target, session='default', new_budget=None, budget=400) — manage context segment (pin, unpin, demote, summarize-request) with policy enforcement",
        },
    },
    "magellan": {
        "module": "grounded_kernel.plugins.magellan",
        "purpose": "magellan code index: compiler-grade symbol graph, ICFG callers/callees, blast radius",
        "verbs": {
            "find": "find(symbol, path=None, budget=400) — symbol lookup across indexed AST",
            "refs": "refs(symbol, direction='in', symbol_id=None, path=None, budget=400) — callers/callees graph traversal",
            "navigate": "navigate(question, budget=400) — natural language query over call graph",
            "impact": "impact(symbol, depth=3, budget=400) — compute blast radius of symbol changes",
        },
    },
    "mirage": {
        "module": "grounded_kernel.plugins.mirage",
        "purpose": "mirage control flow graph: paths, dominance, loops, hotspots, blast zones",
        "verbs": {
            "cfg": "cfg(function, budget=400) — extract control flow graph for function",
            "paths": "paths(function, budget=400) — enumerate execution paths through function",
            "hotspots": "hotspots(budget=400) — compute graph hotspots and complexity hubs",
            "cycles": "cycles(budget=400) — detect recursive cycles in graph",
        },
    },
    "llmgrep": {
        "module": "grounded_kernel.plugins.llmgrep",
        "purpose": "llmgrep structural & semantic search: symbol references, facts, concepts",
        "verbs": {
            "search": "search(query, mode='symbols', budget=400) — structural/semantic search over code index",
        },
    },
    "splice": {
        "module": "grounded_kernel.plugins.splice",
        "purpose": "splice span-safe refactoring: graph-backed patching, rename, code suggestions",
        "verbs": {
            "patch": "patch(file, symbol, patch_file, dry_run=True, budget=400) — span-safe graph patch",
        },
    },
    "memoria": {
        "module": "grounded_kernel.plugins.memoria",
        "purpose": "memoria certified bridge: exact arithmetic, cortex-gated memory, floor-gated recall",
        "verbs": {
            "calc": "calc(expression, budget=400) — certified exact answer or honest abstain (stateless)",
            "memorize": "memorize(claim, budget=300) — cortex-gated admission into the persistent store",
            "recollect": "recollect(query, budget=300) — recall with 0.80 score floor; abstains below it",
            "solve": "solve(equation, budget=300) — symbolic linear equation solver with Cortex certification (stateless)",
            "check_invariants": "check_invariants(trace, budget=300) — validate Rust borrow & C++ RAII traces with Cortex validator (stateless)",
        },
    },
    "web": {
        "module": "grounded_kernel.plugins.web",
        "purpose": "web online research: search HTML endpoint, fetch and extract readable page text",
        "verbs": {
            "search": "search(query, budget=500) — search web via HTML endpoint -> top 5 {title, url, snippet}",
            "fetch": "fetch(url, budget=800) — fetch web page, extract readable text, strip scripts/styles -> {url, title, text}",
        },
    },
    "repomap": {
        "module": "grounded_kernel.plugins.repomap",
        "purpose": "repomap codebase onboarding: detect languages, manifests, build/test layout, and verify command",
        "verbs": {
            "map_repo": "map_repo(path: str, budget: int = 800) -> structured onboarding map",
            "discover_calibration_pairs": "discover_calibration_pairs(path: str = '.', kernel_patterns: list = None, limit: int = 50, budget: int = 800) -> candidate known-good/known-bad calibration pairs",
        },
    },
    "scaffold": {
        "module": "grounded_kernel.plugins.scaffold",
        "purpose": "scaffold new codebase with manifest, git init, fail-first test, and registry entry",
        "verbs": {
            "scaffold": "scaffold(name: str, path: str, lang: str = 'python', verify_cmd: str = None, purpose: str = None) -> proof",
        },
    },
    "gitops": {
        "module": "grounded_kernel.plugins.gitops",
        "purpose": "gitops receipted repository inspection and guarded mutations",
        "verbs": {
            "git_status": "git_status(path: str = '.') -> porcelain status with branch info",
            "git_diff": "git_diff(path: str = '.', staged: bool = False) -> git diff output",
            "git_log": "git_log(path: str = '.', limit: int = 10) -> commit log history",
            "git_commit": "git_commit(path: str = '.', message: str = '', files: list = None) -> guarded commit with proof",
        },
    },
    "ci": {
        "module": "grounded_kernel.plugins.ci",
        "purpose": "ci gate runner with compact digest and failure signatures",
        "verbs": {
            "ci": "ci(path: str = None, verify_cmd: str = None) -> compact gate digest with failure signatures",
        },
    },
}


class PluginContext:
    """What a plugin verb receives: the kernel's plumbing, nothing more.

    ``run`` records receipts through the kernel's runner; ``respond``
    builds the Response through make_response, so provenance, budget
    truncation, and token estimates apply to plugins exactly as to core.
    """

    def __init__(self, kernel, verb_name: str, config: dict):
        self._kernel = kernel
        self.verb_name = verb_name
        self.config = dict(config)

    @property
    def kernel(self):
        return self._kernel

    def run(self, argv: list[str], receipts: list, timeout: int | None = None, cwd: str | None = None, env: dict | None = None):
        """Run argv with the kernel's cwd/timeout; appends a CommandReceipt."""
        return self._kernel._run(argv, receipts, timeout=timeout, cwd=cwd, env=env)

    def respond(self, payload: dict, receipts: list, budget: int) -> Response:
        """The only way a plugin should build its answer."""
        return make_response(
            self.verb_name,
            payload,
            receipts,
            self._kernel._dbs(),
            self._kernel._git_head,
            budget,
        )


class PluginHandle:
    """Lazy face of one plugin. Manifest line until first verb call."""

    def __init__(self, kernel, name: str, entry: dict, config: dict):
        self._kernel = kernel
        self.name = name
        self._module_path = entry["module"]
        self._registry_purpose = entry["purpose"]
        self._config = dict(config)
        self._module = None
        self._manifest = None
        self._verbs = None
        self.quarantined = False
        self.quarantine_reason = None

    # -- state ------------------------------------------------------------

    @property
    def loaded(self) -> bool:
        return self._module is not None

    @property
    def manifest(self) -> dict:
        """Registry line before load; the module's own manifest() after."""
        if self._manifest is not None:
            return dict(self._manifest)
        return {"name": self.name, "purpose": self._registry_purpose}

    @property
    def verbs(self) -> dict:
        """Verb usage lines. Forces a load — that is the point of it."""
        self._load()
        return dict(self._verbs or {})

    # -- loading ----------------------------------------------------------

    def _quarantine(self, reason: str):
        self.quarantined = True
        self.quarantine_reason = reason

    def _load(self):
        if self._module is not None or self.quarantined:
            return
        try:
            if self._module_path.endswith(".py") or "/" in self._module_path:
                file_path = Path(self._module_path)
                spec = importlib.util.spec_from_file_location(self.name, file_path)
                if spec is None or spec.loader is None:
                    raise ImportError(f"Could not load spec for {file_path}")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            else:
                module = importlib.import_module(self._module_path)
        except Exception as exc:
            self._quarantine(
                f"import of {self._module_path} failed: "
                f"{type(exc).__name__}: {exc}"
            )
            return
        try:
            errors = []
            manifest_fn = getattr(module, "manifest", None)
            if not callable(manifest_fn):
                errors.append("module has no manifest() callable")
                manifest = None
            else:
                manifest = manifest_fn()
                if (
                    not isinstance(manifest, dict)
                    or not manifest.get("name")
                    or not manifest.get("purpose")
                ):
                    errors.append(
                        "manifest() must return {'name': ..., 'purpose': ...}"
                    )
            verbs = getattr(module, "VERBS", None)
            if not isinstance(verbs, dict) or not verbs:
                errors.append("VERBS must be a non-empty dict of verb -> usage line")
            else:
                missing = [
                    v for v in verbs if not callable(getattr(module, v, None))
                ]
                if missing:
                    errors.append(
                        f"VERBS names with no module-level callable: {missing}"
                    )
            if errors:
                self._quarantine("contract violation at load: " + "; ".join(errors))
                return
        except Exception as exc:
            self._quarantine(
                f"contract validation raised {type(exc).__name__}: {exc}"
            )
            return
        self._module = module
        self._manifest = manifest
        self._verbs = dict(verbs)

    # -- dispatch ---------------------------------------------------------

    def _quarantine_response(self, verb_name: str) -> Response:
        payload = {
            "plugin": self.name,
            "verb": verb_name,
            "quarantined": True,
            "error": f"plugin {self.name!r} is quarantined; its results are "
            "not served. This is an honest refusal, not a plugin answer.",
            "original_failure": self.quarantine_reason,
            "guidance": "quarantine is not deletion: fix the plugin module "
            "and re-register it (k.plugins.register(...)) to lift the "
            "quarantine. Do not work around it by calling the plugin's "
            "underlying tools blindly.",
        }
        return make_response(
            f"{self.name}.{verb_name}",
            payload,
            [],
            self._kernel._dbs(),
            self._kernel._git_head,
            300,
        )

    def __getattr__(self, verb_name: str):
        if verb_name.startswith("_"):
            raise AttributeError(verb_name)
        if self.quarantined:
            return lambda *a, **k: self._quarantine_response(verb_name)
        self._load()
        if self.quarantined:
            return lambda *a, **k: self._quarantine_response(verb_name)
        if verb_name not in self._verbs:
            usage = "\n".join(f"  {line}" for line in self._verbs.values())
            raise UnknownVerbError(
                f"Unknown verb {verb_name!r} on plugin {self.name!r}.\n"
                f"Valid plugin verbs:\n{usage}"
            )
        fn = getattr(self._module, verb_name)

        def invoke(*args, budget: int = 400, **kwargs) -> Response:
            if self.quarantined:
                return self._quarantine_response(verb_name)
            ctx = PluginContext(
                self._kernel, f"{self.name}.{verb_name}", self._config
            )
            try:
                result = fn(ctx, *args, budget=budget, **kwargs)
            except Exception as exc:
                self._quarantine(
                    f"{self.name}.{verb_name} raised "
                    f"{type(exc).__name__}: {exc}"
                )
                return self._quarantine_response(verb_name)
            if not isinstance(result, Response):
                # Structural guard, same style as core: output that did not
                # flow through respond()/make_response never reaches the
                # caller. The plugin is quarantined for producing it.
                self._quarantine(
                    f"{self.name}.{verb_name} returned "
                    f"{type(result).__name__}, not a Response; plugin output "
                    "must flow through ctx.respond() so the provenance and "
                    "budget machinery applies"
                )
                return self._quarantine_response(verb_name)
            return result

        return invoke

    def __repr__(self) -> str:
        state = (
            "quarantined" if self.quarantined else ("loaded" if self.loaded else "at rest")
        )
        return f"<PluginHandle {self.name} ({state})>"


class PluginManager:
    """Owns the plugin registry for one Kernel. Accessed as k.plugins."""

    def __init__(self, kernel):
        self._kernel = kernel
        self._registry = {
            name: dict(entry) for name, entry in _PLUGIN_REGISTRY.items()
        }
        self._handles: dict[str, PluginHandle] = {}
        self._dynamic_registry: set[str] = set()
        self._checkpoints: dict[int, set[str]] = {}
        self._checkpoint_seq: int = 0

    def checkpoint(self) -> int:
        """Create a rollback checkpoint of currently registered dynamic plugins."""
        self._checkpoint_seq += 1
        self._checkpoints[self._checkpoint_seq] = set(self._dynamic_registry)
        return self._checkpoint_seq

    def rollback_to_checkpoint(self, checkpoint_id: int) -> list[str]:
        """Unwind all plugins registered after the specified checkpoint was created."""
        target_set = self._checkpoints.get(checkpoint_id, set())
        current_plugins = list(self._dynamic_registry)
        unwound = []
        for name in current_plugins:
            if name not in target_set:
                if self.unregister_plugin(name):
                    unwound.append(name)
        return unwound

    def unregister_plugin(self, name: str) -> bool:
        """Safely deregister a plugin, removing its verbs and module reference."""
        if name in self._registry:
            self._registry.pop(name, None)
            self._handles.pop(name, None)
            self._dynamic_registry.discard(name)
            return True
        return False

    def register(self, name: str, module: str, purpose: str, dynamic: bool = False):
        """Register (or re-register) a plugin module.

        Re-registering resets any prior handle — including a quarantine,
        which is the intended way to lift one after fixing the module.
        """
        if not name or not isinstance(name, str):
            raise KernelError("plugin name must be a non-empty string")
        self._registry[name] = {"module": module, "purpose": purpose}
        self._handles.pop(name, None)
        if dynamic:
            self._dynamic_registry.add(name)

    def register_code(
        self,
        name: str,
        code: str,
        purpose: str | None = None,
        persist_dir: str | Path | None = None,
    ) -> PluginHandle:
        """Validate, persist to disk, and register Python plugin code live."""
        if not name or not isinstance(name, str):
            raise KernelError("plugin name must be a non-empty string")
        if not code or not isinstance(code, str):
            raise KernelError("plugin code must be a non-empty string")

        # 1. AST syntax validation
        try:
            ast.parse(code)
        except SyntaxError as e:
            raise KernelError(f"Plugin code syntax error: {e}")

        # 2. Target path resolution
        if persist_dir:
            base_dir = Path(persist_dir)
        else:
            base_dir = Path.home() / ".grounded_kernel" / "plugins"
        base_dir.mkdir(parents=True, exist_ok=True)
        file_path = base_dir / f"{name}.py"
        file_path.write_text(code, encoding="utf-8")

        # 3. Derive purpose if not explicitly provided
        extracted_purpose = purpose
        if not extracted_purpose:
            try:
                # Lightweight contract check on raw code
                tree = ast.parse(code)
                for node in tree.body:
                    if isinstance(node, ast.FunctionDef) and node.name == "manifest":
                        extracted_purpose = f"Dynamic plugin {name}"
            except Exception:
                extracted_purpose = f"Dynamic plugin {name}"
        if not extracted_purpose:
            extracted_purpose = f"Dynamic plugin {name}"

        # 4. Register and load
        self.register(name, str(file_path), extracted_purpose, dynamic=True)
        handle = self.plugin(name)
        handle._load()
        if handle.quarantined:
            raise KernelError(f"Plugin {name} quarantined on registration: {handle.quarantine_reason}")
        return handle

    def load_persisted_plugins(self, plugins_dir: str | Path | None = None) -> int:
        """Scan disk and register all valid persisted plugins."""
        base_dir = Path(plugins_dir) if plugins_dir else Path.home() / ".grounded_kernel" / "plugins"
        if not base_dir.exists() or not base_dir.is_dir():
            return 0

        loaded_count = 0
        for py_file in sorted(base_dir.glob("*.py")):
            plugin_name = py_file.stem
            if plugin_name.startswith("__") or plugin_name in self._registry:
                continue
            try:
                self.register(plugin_name, str(py_file), f"Persisted plugin {plugin_name}")
                loaded_count += 1
            except Exception:
                pass
        return loaded_count

    def listing(self) -> dict:
        """name -> one-line manifest. Never imports a plugin module.

        Quarantined plugins are advertised as quarantined — hiding them
        would be the dishonest option.
        """
        out = {}
        for name, entry in sorted(self._registry.items()):
            handle = self._handles.get(name)
            if handle is not None and handle.quarantined:
                out[name] = f"{name} — QUARANTINED ({handle.quarantine_reason})"
            else:
                out[name] = f"{name} — {entry['purpose']}"
        return out

    def find_verb_owner(self, verb_name: str) -> str | None:
        """Which registered plugin declares this flat verb name, without
        loading any plugin module (reads the static registry's duplicated
        verbs map). Returns None if no plugin claims it, or if more than one
        does — an ambiguous name must go through the namespaced
        ``k.plugins.<name>.<verb>`` form instead of flat dispatch."""
        owners = [
            name
            for name, entry in self._registry.items()
            if verb_name in entry.get("verbs", {})
        ]
        return owners[0] if len(owners) == 1 else None

    def all_verbs(self) -> dict[str, str]:
        """Flat verb name -> usage line, for every non-ambiguous plugin verb
        (one not also claimed by a core Kernel method or by another
        plugin — those remain reachable only via ``k.plugins.<name>.<verb>``).
        Static, at-rest: no plugin module is imported to build this."""
        counts: dict[str, int] = {}
        for entry in self._registry.values():
            for verb_name in entry.get("verbs", {}):
                counts[verb_name] = counts.get(verb_name, 0) + 1
        # Check the CLASS, not the instance: hasattr(instance, x) would
        # trigger Kernel.__getattr__'s own plugin fallback (see below) and
        # report every resolvable plugin verb as "already a core method".
        kernel_cls = type(self._kernel)
        out: dict[str, str] = {}
        for entry in self._registry.values():
            for verb_name, usage in entry.get("verbs", {}).items():
                if counts[verb_name] == 1 and not hasattr(kernel_cls, verb_name):
                    out[verb_name] = usage
        return out

    def plugin(self, name: str, **config) -> PluginHandle:
        """Get the handle for a plugin. config (e.g. addr= for envoy) is
        passed to every verb invocation via ctx.config."""
        if name not in self._registry:
            known = ", ".join(sorted(self._registry)) or "(none)"
            raise UnknownVerbError(
                f"Unknown plugin {name!r}. Registered plugins: {known}"
            )
        if name not in self._handles or config:
            self._handles[name] = PluginHandle(
                self._kernel, name, self._registry[name], config
            )
        return self._handles[name]

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._registry:
            return self.plugin(name)
        known = ", ".join(sorted(self._registry)) or "(none)"
        raise UnknownVerbError(
            f"Unknown plugin {name!r}. Registered plugins: {known}"
        )
