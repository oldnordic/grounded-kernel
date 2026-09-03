"""GKH Repository Registry (P3).

Manages ~/.gkh/registry.json mapping repo names to paths and default verification commands.
Enforces that pipelines dispatched with --repo execute within the correct cwd.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Any, Optional


_DEFAULT_REGISTRY_PATH = Path.home() / ".gkh" / "registry.json"


def get_registry_path() -> Path:
    """Returns registry file path, customizable via GKH_REGISTRY_PATH env var."""
    override = os.environ.get("GKH_REGISTRY_PATH")
    if override:
        return Path(override).expanduser()
    return _DEFAULT_REGISTRY_PATH


class RepoRegistry:
    """Persistent registry of target code repositories for GKH Factory execution."""

    def __init__(self, registry_file: Optional[Path] = None):
        self.registry_file = registry_file or get_registry_path()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if not self.registry_file.exists():
            return {}
        try:
            return json.loads(self.registry_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self, data: Dict[str, Dict[str, Any]]) -> None:
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        self.registry_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def add(
        self,
        name: str,
        path: str | Path,
        verify_cmd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        kernel_patterns: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Registers a new repository. Path must exist."""
        p = Path(path).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Cannot register repository '{name}': path '{p}' does not exist.")
        if not p.is_dir():
            raise NotADirectoryError(f"Cannot register repository '{name}': path '{p}' is not a directory.")

        data = self._load()
        entry: Dict[str, Any] = {
            "name": name,
            "path": str(p),
            "verify_cmd": verify_cmd or "cargo test --lib",
            "env": env or {},
        }
        if kernel_patterns is not None:
            entry["kernel_patterns"] = kernel_patterns
        data[name] = entry
        self._save(data)
        return entry

    def get(self, name: str) -> Dict[str, Any]:
        """Retrieves a repository record. Raises KeyError with helpful list if not found."""
        data = self._load()
        if name not in data:
            registered = list(data.keys())
            msg = f"Unknown repository '{name}'."
            if registered:
                msg += f" Registered repositories: {', '.join(registered)}"
            else:
                msg += " No repositories are currently registered. Use 'gkh registry add <name> <path>' to register one."
            raise KeyError(msg)
        return data[name]

    def remove(self, name: str) -> bool:
        """Removes a repository from the registry."""
        data = self._load()
        if name in data:
            del data[name]
            self._save(data)
            return True
        return False

    def list_all(self) -> Dict[str, Dict[str, Any]]:
        """Returns all registered repositories."""
        return self._load()


def format_registry_report(registry: Optional[RepoRegistry] = None) -> str:
    """Renders formatted CLI view of registered repositories."""
    reg = registry or RepoRegistry()
    repos = reg.list_all()
    lines = [
        "============================================================",
        "=== GKH REPOSITORY REGISTRY ===",
        "============================================================",
    ]
    if not repos:
        lines.append("No repositories registered.")
        lines.append("Use 'gkh registry add <name> <path> [--verify-cmd \"<cmd>\"]' to register.")
    else:
        for name, info in sorted(repos.items()):
            lines.append(f"📁 [{name}]")
            lines.append(f"   Path:       {info.get('path')}")
            lines.append(f"   Verify Cmd: {info.get('verify_cmd')}")
            if info.get("env"):
                lines.append(f"   Env:        {info.get('env')}")
    lines.append("============================================================")
    return "\n".join(lines)
