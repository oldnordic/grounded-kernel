"""GKH Scaffold Plugin (scaffold).

Provides `k.scaffold(name, path, lang="python"|"rust", verify_cmd=None, purpose=None)`:
- Initializes directory, git repository, minimal manifest, clean README
- Creates fail-first test harness
- Registers in GKH registry (~/.gkh/registry.json)
- Refuses non-empty directories without overwriting
- Returns repomap as proof of structure
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Any, Optional

from ..responses import Response
from ..registry import RepoRegistry, get_registry_path


_MANIFEST = {
    "name": "scaffold",
    "purpose": "scaffold new codebase with manifest, git init, fail-first test, and registry entry",
}

VERBS = {
    "scaffold": "scaffold(name: str, path: str, lang: str = 'python', verify_cmd: str = None, purpose: str = None) -> proof",
}


def manifest() -> Dict[str, str]:
    return dict(_MANIFEST)


def scaffold(
    ctx,
    name: str,
    path: str,
    lang: str = "python",
    verify_cmd: Optional[str] = None,
    purpose: Optional[str] = None,
    budget: int = 600,
) -> Response:
    """Scaffold a new project with git, manifest, fail-first test, and register in GKH registry."""
    receipts: list = []
    p = Path(path).resolve()

    if p.exists():
        if p.is_file() or (p.is_dir() and any(p.iterdir())):
            payload = {
                "available": False,
                "error": f"Refused: target path '{p}' already exists and is not empty.",
            }
            return ctx.respond(payload, receipts, budget=budget)

    p.mkdir(parents=True, exist_ok=True)
    lang_norm = lang.strip().lower()

    # 1. git init
    ctx.run(["git", "init"], receipts, cwd=str(p))

    # 2. Manifest and source layout
    clean_purpose = purpose.strip() if purpose else f"{name} repository"
    default_verify = "python3 -m unittest" if lang_norm == "python" else "cargo test --lib"

    if lang_norm == "python":
        pyproject_content = (
            f"[project]\n"
            f'name = "{name}"\n'
            f'version = "0.1.0"\n'
            f'description = "{clean_purpose}"\n'
            f"dependencies = []\n\n"
            f"[build-system]\n"
            f'requires = ["setuptools>=61.0"]\n'
            f'build-backend = "setuptools.build_meta"\n'
        )
        (p / "pyproject.toml").write_text(pyproject_content, encoding="utf-8")

        pkg_dir = p / "src" / name.replace("-", "_")
        pkg_dir.mkdir(parents=True, exist_ok=True)
        (pkg_dir / "__init__.py").write_text(f'"""{name} package."""\n\n__version__ = "0.1.0"\n', encoding="utf-8")

        tests_dir = p / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_py = (
            "import unittest\n\n"
            "class TestInitialScaffold(unittest.TestCase):\n"
            "    def test_scaffold_fail_first(self):\n"
            '        self.fail("Fail-first scaffold test")\n\n'
            'if __name__ == "__main__":\n'
            "    unittest.main()\n"
        )
        (tests_dir / "test_initial.py").write_text(test_py, encoding="utf-8")

    elif lang_norm == "rust":
        cargo_content = (
            f"[package]\n"
            f'name = "{name}"\n'
            f'version = "0.1.0"\n'
            f'edition = "2021"\n'
            f'description = "{clean_purpose}"\n\n'
            f"[dependencies]\n"
        )
        (p / "Cargo.toml").write_text(cargo_content, encoding="utf-8")

        src_dir = p / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "lib.rs").write_text(f"//! {name} crate.\n\npub fn is_ready() -> bool {{\n    true\n}}\n", encoding="utf-8")

        tests_dir = p / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_rs = (
            "#[test]\n"
            "fn test_scaffold_fail_first() {\n"
            '    assert!(false, "Fail-first scaffold test");\n'
            "}\n"
        )
        (tests_dir / "test_initial.rs").write_text(test_rs, encoding="utf-8")
    else:
        # Generic scaffold
        (p / "src").mkdir(parents=True, exist_ok=True)
        (p / "tests").mkdir(parents=True, exist_ok=True)

    # 3. Clean README (title + purpose only, zero placeholders)
    readme_content = f"# {name}\n\n{clean_purpose}\n"
    (p / "README.md").write_text(readme_content, encoding="utf-8")

    # 4. .gitignore
    gitignore_content = "__pycache__/\n*.pyc\ntarget/\n.venv/\n.gkh/\n"
    (p / ".gitignore").write_text(gitignore_content, encoding="utf-8")

    # 5. Initial git commit
    ctx.run(["git", "add", "-A"], receipts, cwd=str(p))
    ctx.run(["git", "commit", "-m", f"gkh: initial scaffold for {name}"], receipts, cwd=str(p))

    # 6. Register in GKH registry
    effective_verify = verify_cmd or default_verify
    reg = RepoRegistry(get_registry_path())
    reg.add(name=name, path=p, verify_cmd=effective_verify)

    # 7. Generate repomap proof
    repomap_resp = ctx._kernel.map_repo(str(p))
    repomap_data = repomap_resp.payload if repomap_resp else {}

    payload = {
        "available": True,
        "name": name,
        "path": str(p),
        "lang": lang,
        "verify_cmd": effective_verify,
        "registered": True,
        "repomap": repomap_data,
    }
    return ctx.respond(payload, receipts, budget=budget)
