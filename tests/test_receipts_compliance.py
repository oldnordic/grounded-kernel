"""Static compliance guard: receipts.py is the ONLY production module allowed
to invoke raw subprocess/os process-spawning calls. Every other module must go
through receipts.run_command so provenance is structural, not prose.

AST-based (not regex) so pattern-data modules like audit_security.py — whose
regex literals describe banned calls — do not false-positive.
"""

import ast
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src" / "grounded_kernel"

# Files exempt from the guard, each with a mandatory one-line justification.
# Must stay EMPTY — receipts.py is skipped by name, not via this list.
ALLOWLIST: dict[str, str] = {}

BANNED_SUBPROCESS_CALLS = frozenset(
    {"run", "check_output", "check_call", "Popen", "call", "getoutput", "getstatusoutput"}
)
BANNED_OS_CALLS = frozenset({"system", "popen", "spawnl", "spawnv", "execv", "execvp"})


def _banned_calls(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    subprocess_aliases = {"subprocess"}
    os_aliases = {"os"}
    bare_imports: dict[str, str] = {}  # local name -> "subprocess.run" style origin
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    subprocess_aliases.add(alias.asname or "subprocess")
                elif alias.name == "os":
                    os_aliases.add(alias.asname or "os")
        elif isinstance(node, ast.ImportFrom):
            if node.module == "subprocess":
                for alias in node.names:
                    if alias.name in BANNED_SUBPROCESS_CALLS:
                        bare_imports[alias.asname or alias.name] = f"subprocess.{alias.name}"
            elif node.module == "os":
                for alias in node.names:
                    if alias.name in BANNED_OS_CALLS:
                        bare_imports[alias.asname or alias.name] = f"os.{alias.name}"

    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if func.value.id in subprocess_aliases and func.attr in BANNED_SUBPROCESS_CALLS:
                hits.append(f"line {node.lineno}: subprocess.{func.attr}()")
            elif func.value.id in os_aliases and func.attr in BANNED_OS_CALLS:
                hits.append(f"line {node.lineno}: os.{func.attr}()")
        elif isinstance(func, ast.Name) and func.id in bare_imports:
            hits.append(f"line {node.lineno}: {bare_imports[func.id]}() imported bare")
    return hits


class TestReceiptsCompliance(unittest.TestCase):
    def test_no_raw_subprocess_outside_receipts(self):
        offenders = []
        for path in sorted(SRC_DIR.rglob("*.py")):
            rel = path.relative_to(SRC_DIR)
            if rel == Path("receipts.py"):
                continue
            if str(rel) in ALLOWLIST:
                continue  # justified: ALLOWLIST[str(rel)]
            for hit in _banned_calls(path):
                offenders.append(f"{rel}: {hit}")
        self.assertEqual(
            offenders,
            [],
            "raw process-spawning calls outside receipts.py — route them "
            "through receipts.run_command:\n" + "\n".join(offenders),
        )

    def test_allowlist_entries_are_justified(self):
        for rel, justification in ALLOWLIST.items():
            self.assertTrue(justification.strip(), f"allowlist entry {rel} lacks a justification")
            self.assertTrue((SRC_DIR / rel).is_file(), f"allowlist entry {rel} does not exist")


if __name__ == "__main__":
    unittest.main()
