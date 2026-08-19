#!/usr/bin/env python3
"""Script to generate rule graph seed from atheneum incident memories."""

import sys
from pathlib import Path

# Add src to path if running directly
repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root / "src"))

from grounded_kernel.rules import DEFAULT_ATHENEUM_DB, seed_rule_graph


def main() -> int:
    """Generate rule graph seed from atheneum incidents."""
    db_path = DEFAULT_ATHENEUM_DB
    if len(sys.argv) > 1:
        db_path = Path(sys.argv[1])

    if not db_path.exists():
        print(f"Error: Atheneum database not found at {db_path}", file=sys.stderr)
        return 1

    output_path = repo_root / "data" / "rule_graph_seed.json"
    if len(sys.argv) > 2:
        output_path = Path(sys.argv[2])

    print(f"Reading incident memories from {db_path}...")
    nodes = seed_rule_graph(db_path=db_path, output_path=output_path)
    print(f"Generated rule graph seed with {len(nodes)} nodes at {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())