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
# module's manifest() on purpose — reading manifest() would require the
# import this registry exists to defer.
_PLUGIN_REGISTRY = {
    "atheneum": {
        "module": "grounded_kernel.plugins.atheneum",
        "purpose": "atheneum memory graph: decision threads, task kanban, session digests",
    },
    "envoy": {
        "module": "grounded_kernel.plugins.envoy",
        "purpose": "envoy coordination bus: messages, heartbeat, agent presence",
    },
    "context_manage": {
        "module": "grounded_kernel.plugins.context_manage",
        "purpose": "model-callable context management: inspect and manage context segment policy & state",
    },
    "magellan": {
        "module": "grounded_kernel.plugins.magellan",
        "purpose": "magellan code index: compiler-grade symbol graph, ICFG callers/callees, blast radius",
    },
    "mirage": {
        "module": "grounded_kernel.plugins.mirage",
        "purpose": "mirage control flow graph: paths, dominance, loops, hotspots, blast zones",
    },
    "llmgrep": {
        "module": "grounded_kernel.plugins.llmgrep",
        "purpose": "llmgrep structural & semantic search: symbol references, facts, concepts",
    },
    "splice": {
        "module": "grounded_kernel.plugins.splice",
        "purpose": "splice span-safe refactoring: graph-backed patching, rename, code suggestions",
    },
    "memoria": {
        "module": "grounded_kernel.plugins.memoria",
        "purpose": "memoria certified bridge: exact arithmetic, cortex-gated memory, floor-gated recall",
    },
    "web": {
        "module": "grounded_kernel.plugins.web",
        "purpose": "web online research: search HTML endpoint, fetch and extract readable page text",
    },
    "repomap": {
        "module": "grounded_kernel.plugins.repomap",
        "purpose": "repomap codebase onboarding: detect languages, manifests, build/test layout, and verify command",
    },
    "scaffold": {
        "module": "grounded_kernel.plugins.scaffold",
        "purpose": "scaffold new codebase with manifest, git init, fail-first test, and registry entry",
    },
    "gitops": {
        "module": "grounded_kernel.plugins.gitops",
        "purpose": "gitops receipted repository inspection and guarded mutations",
    },
    "ci": {
        "module": "grounded_kernel.plugins.ci",
        "purpose": "ci gate runner with compact digest and failure signatures",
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
