"""GKH Codebase Onboarding & Repository Map Plugin (repomap).

Provides `k.map_repo(path)` returning a structured repository map:
- Authoritative manifest detection (Cargo.toml, pyproject.toml, package.json, go.mod)
- Fallback language breakdown by file share
- Honest command detection (returns "UNKNOWN" when unconfident, zero fabrication)
- Magellan code index detection
- Git state tracking through kernel receipts
- Conductor track & readiness counts
"""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Dict, Any, List, Optional
try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None  # type: ignore

from ..responses import Response


_MANIFEST = {
    "name": "repomap",
    "purpose": "repomap codebase onboarding: detect languages, manifests, build/test layout, and verify command",
}

VERBS = {
    "map_repo": "map_repo(path: str, budget: int = 800) -> structured onboarding map",
}


def manifest() -> Dict[str, str]:
    return dict(_MANIFEST)


# Language extension mapping
_EXT_LANG_MAP = {
    ".rs": "Rust",
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".java": "Java",
    ".sh": "Shell",
}

_IGNORED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "target", "build", "dist",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache"
}

# Explicit GPU-sounding feature names and kernel indicators (spec requirement 1)
_GPU_FEATURE_NAMES = ("hip", "cuda", "gpu", "metal", "vulkan")
_KERNEL_EXTENSIONS = {".cu", ".hip", ".cuh"}
_KERNEL_DIR_NAMES = {"hip_kernels", "cuda_kernels", "kernels"}


def _detect_kernel_presence(root: Path) -> tuple[bool, Optional[str]]:
    """Scans repo for kernel source files (.cu, .hip, .cuh) or kernel directories.

    Returns (has_kernels, kernel_patterns_suggested) where kernel_patterns_suggested
    is a comma-separated glob pattern string (e.g. '*.cu,*.hip,hip_kernels/*') or None.
    """
    found_exts: set[str] = set()
    found_dirs: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith(".")]
        for d in dirnames:
            if d in _KERNEL_DIR_NAMES:
                found_dirs.add(d)
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext in _KERNEL_EXTENSIONS:
                found_exts.add(ext)

    has_kernels = bool(found_exts or found_dirs)
    if not has_kernels:
        return False, None

    patterns: list[str] = [f"*{ext}" for ext in sorted(found_exts)]
    patterns.extend(f"{d}/*" for d in sorted(found_dirs))
    return True, ",".join(patterns)


def _scan_languages(root: Path) -> List[Dict[str, Any]]:
    """Computes top 3 language shares by file count."""
    counts: Counter[str] = Counter()
    total_files = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith(".")]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext in _EXT_LANG_MAP:
                counts[_EXT_LANG_MAP[ext]] += 1
                total_files += 1

    if total_files == 0:
        return []

    top3 = counts.most_common(3)
    return [{"lang": lang, "share": round(count / total_files, 4)} for lang, count in top3]


def _detect_manifests(root: Path) -> Dict[str, str]:
    """Detects authoritative package/build manifests."""
    manifests: Dict[str, str] = {}
    if (root / "Cargo.toml").exists():
        manifests["cargo"] = "Cargo.toml"
    if (root / "pyproject.toml").exists():
        manifests["python"] = "pyproject.toml"
    elif (root / "setup.py").exists():
        manifests["python"] = "setup.py"
    elif (root / "requirements.txt").exists():
        manifests["python"] = "requirements.txt"
    if (root / "package.json").exists():
        manifests["node"] = "package.json"
    if (root / "go.mod").exists():
        manifests["go"] = "go.mod"
    if (root / "CMakeLists.txt").exists():
        manifests["cmake"] = "CMakeLists.txt"
    if (root / "Makefile").exists():
        manifests["make"] = "Makefile"
    return manifests


def _detect_commands(root: Path, manifests: Dict[str, str]) -> tuple[str, str, str]:
    """Detects build, test, and suggested verify commands with honest UNKNOWN fallback."""
    # 1. Cargo (Rust)
    if "cargo" in manifests:
        build_cmd = "cargo build"
        test_cmd = "cargo test --lib"
        verify_cmd = "cargo test --lib"

        cargo_path = root / "Cargo.toml"
        parsed_features: Dict[str, Any] = {}
        if tomllib is not None and cargo_path.exists():
            try:
                data = tomllib.loads(cargo_path.read_text(encoding="utf-8"))
                features = data.get("features", {})
                if isinstance(features, dict):
                    parsed_features = features
            except Exception:
                pass

        has_kernels, _ = _detect_kernel_presence(root)

        # Cross-reference explicit GPU features against kernel file presence
        matched_feature: Optional[str] = None
        if has_kernels:
            for feat_name in _GPU_FEATURE_NAMES:
                if feat_name in parsed_features:
                    matched_feature = feat_name
                    break

        if matched_feature:
            test_cmd += f" --features {matched_feature}"
            verify_cmd += f" --features {matched_feature}"

        # If kernel files are detected at all, append -- --test-threads=1
        if has_kernels:
            test_cmd += " -- --test-threads=1"
            verify_cmd += " -- --test-threads=1"

        return build_cmd, test_cmd, verify_cmd

    # 2. Python
    if "python" in manifests:
        build_cmd = "pip install -e ."
        # Distinguish between unittest and pytest
        uses_pytest = False
        if (root / "pytest.ini").exists():
            uses_pytest = True
        elif (root / "pyproject.toml").exists():
            try:
                pyproj_text = (root / "pyproject.toml").read_text(encoding="utf-8")
                # Only an explicit config section proves pytest is the runner;
                # a bare "pytest" dependency string proves nothing.
                if "[tool.pytest.ini_options]" in pyproj_text:
                    uses_pytest = True
            except Exception:
                pass
        if not uses_pytest and (root / "setup.cfg").exists():
            try:
                if "[tool:pytest]" in (root / "setup.cfg").read_text(encoding="utf-8"):
                    uses_pytest = True
            except Exception:
                pass

        if not uses_pytest:
            # Test-file style probe: majority of marked styles decides the runner.
            # A few pytest-style files in a unittest suite (or vice versa) must not flip it.
            test_dir = root / "tests" if (root / "tests").exists() else (root / "test" if (root / "test").exists() else None)
            if test_dir:
                pytest_files = 0
                unittest_files = 0
                for py_file in test_dir.glob("*.py"):
                    try:
                        content = py_file.read_text(encoding="utf-8")
                        if "import pytest" in content or "pytest.mark" in content:
                            pytest_files += 1
                        if "unittest.TestCase" in content or "import unittest" in content:
                            unittest_files += 1
                    except Exception:
                        pass
                if pytest_files > unittest_files:
                    uses_pytest = True

        if uses_pytest:
            return build_cmd, "python -m pytest tests/ -q", "python -m pytest tests/ -q"
        else:
            return build_cmd, "python -m unittest discover -s tests", "python -m unittest discover -s tests"

    # 3. Node.js
    if "node" in manifests:
        build_cmd = "UNKNOWN"
        pkg_file = root / "package.json"
        try:
            pkg_data = json.loads(pkg_file.read_text(encoding="utf-8"))
            scripts = pkg_data.get("scripts", {})
            if "build" in scripts:
                build_cmd = "npm run build"
        except Exception:
            pass
        return build_cmd, "npm test", "npm test"

    # 4. Go
    if "go" in manifests:
        return "go build ./...", "go test ./...", "go test ./..."

    # 5. Honest UNKNOWN fallback (Zero fabrication)
    return "UNKNOWN", "UNKNOWN", "UNKNOWN"


def _detect_layout(root: Path) -> tuple[List[str], List[str], List[str]]:
    """Detects source dirs, test dirs, and key entry points."""
    src_dirs: List[str] = []
    test_dirs: List[str] = []
    entry_points: List[str] = []

    for name in ["src", "lib", "pkg", "app", "core", "packages"]:
        if (root / name).is_dir():
            src_dirs.append(name)

    for name in ["tests", "test", "spec", "testing"]:
        if (root / name).is_dir():
            test_dirs.append(name)

    for ep in [
        "src/main.rs", "src/lib.rs", "main.py", "app.py",
        "src/index.ts", "src/index.js", "index.ts", "index.js", "main.go"
    ]:
        if (root / ep).exists():
            entry_points.append(ep)

    return src_dirs, test_dirs, entry_points


def _detect_code_index(root: Path) -> Dict[str, Any]:
    """Checks for Magellan code index database."""
    repo_name = root.name
    candidates = [
        Path.home() / ".magellan" / repo_name / f"{repo_name}.db",
        root / ".magellan" / f"{repo_name}.db",
        root / ".magellan" / "magellan.db",
    ]
    for db_path in candidates:
        if db_path.exists():
            return {"magellan_db": str(db_path), "present": True}
    return {"magellan_db": None, "present": False}


def _detect_conductor_tracks(root: Path) -> Dict[str, int]:
    """Counts total tracks and READY work orders in conductor/tracks/."""
    tracks_dir = root / "conductor" / "tracks"
    if not tracks_dir.is_dir():
        return {"tracks": 0, "ready": 0}

    total = 0
    ready = 0
    for entry in sorted(tracks_dir.iterdir()):
        if entry.is_dir() and not entry.name.startswith("."):
            total += 1
            meta_file = entry / "metadata.json"
            status = "READY"
            if meta_file.exists():
                try:
                    data = json.loads(meta_file.read_text(encoding="utf-8"))
                    status = data.get("status", "READY").upper()
                except Exception:
                    pass
            if status == "READY":
                ready += 1

    return {"tracks": total, "ready": ready}


def map_repo(ctx, path: str = ".", budget: int = 800) -> Response:
    """Produces a complete, structured codebase onboarding map."""
    receipts: list = []
    target = Path(path).expanduser().resolve()

    # 1. Nonexistent path -> Honest Unavailability (Zero traceback)
    if not target.exists():
        payload = {
            "path": str(target),
            "exists": False,
            "available": False,
            "reason": f"Path '{target}' does not exist",
        }
        return ctx.respond(payload, receipts, budget=budget)

    if target.is_file():
        target = target.parent

    # 2. Languages & Manifests
    languages = _scan_languages(target)
    manifests = _detect_manifests(target)

    # 3. Command Detection
    build_cmd, test_cmd, verify_cmd_suggested = _detect_commands(target, manifests)

    # 4. Layout & Entry points
    src_dirs, test_dirs, entry_points = _detect_layout(target)

    # 5. Code Index
    code_index = _detect_code_index(target)

    # 6. Kernel Patterns Suggestion
    _, kernel_patterns_suggested = _detect_kernel_presence(target)

    # 7. Git state through receipts layer
    git_head = None
    git_branch = None
    git_dirty = False
    try:
        r_head = ctx.run(["git", "-C", str(target), "rev-parse", "HEAD"], receipts)
        if r_head.returncode == 0:
            git_head = r_head.stdout.strip()

        r_branch = ctx.run(["git", "-C", str(target), "rev-parse", "--abbrev-ref", "HEAD"], receipts)
        if r_branch.returncode == 0:
            git_branch = r_branch.stdout.strip()

        r_status = ctx.run(["git", "-C", str(target), "status", "--porcelain"], receipts)
        if r_status.returncode == 0:
            git_dirty = bool(r_status.stdout.strip())
    except Exception:
        pass

    # 8. Conductor Tracks
    conductor = _detect_conductor_tracks(target)

    payload = {
        "path": str(target),
        "exists": True,
        "languages": languages,
        "manifests": manifests,
        "build_cmd": build_cmd,
        "test_cmd": test_cmd,
        "verify_cmd_suggested": verify_cmd_suggested,
        "kernel_patterns_suggested": kernel_patterns_suggested,
        "src_dirs": src_dirs,
        "test_dirs": test_dirs,
        "entry_points": entry_points,
        "code_index": code_index,
        "git": {
            "head": git_head,
            "branch": git_branch,
            "dirty": git_dirty,
        },
        "conductor": conductor,
    }

    return ctx.respond(payload, receipts, budget=budget)
