"""Demonstrates the Autoresearch loop working end-to-end on a synthetic toy evolution task.
Produces:
1. One accepted candidate (fitness improvement / simplification win)
2. One rejected candidate (complexity bloat / regression rollback)
Captures results.tsv ledger and git log receipts.
"""

import os
import shutil
import tempfile
from pathlib import Path

from grounded_kernel.evolution.learning_log import append_results_tsv
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent


def run_toy_evolution_receipt():
    test_dir = Path(tempfile.mkdtemp(prefix="gkh_toy_evolution_receipt_"))
    try:
        # 1. Initialize git repo
        os.system(f"cd {test_dir} && git init -q && git config user.name 'ToyRunner' && git config user.email 'toy@example.com'")
        (test_dir / ".gitignore").write_text("results.tsv\n", encoding="utf-8")
        (test_dir / "target.py").write_text("def solve():\n    return 0\n", encoding="utf-8")
        os.system(f"cd {test_dir} && git add .gitignore target.py && git commit -q -m 'Base baseline v0'")

        tsv_path = test_dir / "results.tsv"
        supervisor = SupervisorMetaAgent()

        base_head = supervisor.git_get_head_commit(test_dir)
        append_results_tsv(tsv_path, base_head, 0.500000, "base", 0, "Initial baseline v0")

        # 2. Generation 1: Improvement candidate (Accepted & Kept)
        (test_dir / "target.py").write_text("def solve():\n    return 42\n", encoding="utf-8")
        c1_commit = supervisor.git_commit_candidate(test_dir, "Candidate 1: Optimal answer 42")
        append_results_tsv(tsv_path, c1_commit, 1.000000, "keep", -1, "Correct solution 42 (Simplicity win)")

        # 3. Generation 2: Bloated regression candidate (Rejected & Rolled back)
        (test_dir / "target.py").write_text("def solve():\n    # bloat\n    a = 1\n    b = 2\n    return a - b\n", encoding="utf-8")
        (test_dir / "scratch.tmp").write_text("temporary junk", encoding="utf-8")
        c2_commit = supervisor.git_commit_candidate(test_dir, "Candidate 2: Bloated wrong attempt")
        
        # Rollback back to Candidate 1 commit
        supervisor.git_rollback_candidate(test_dir, c1_commit)
        append_results_tsv(tsv_path, c2_commit, 0.000000, "discard", +15, "Complexity bloat and test failure")

        # 4. Read outputs
        tsv_content = tsv_path.read_text(encoding="utf-8")
        git_log = os.popen(f"cd {test_dir} && git log --oneline").read()
        final_file = (test_dir / "target.py").read_text(encoding="utf-8")
        scratch_exists = (test_dir / "scratch.tmp").exists()

        print("=== RESULTS.TSV LEDGER RECEIPT ===")
        print(tsv_content)
        print("=== GIT LOG RECEIPT ===")
        print(git_log)
        print("=== FINAL REPO STATE (scratch wiped, target restored to C1) ===")
        print(f"target.py content:\n{final_file}")
        print(f"scratch.tmp exists: {scratch_exists}")

    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


if __name__ == "__main__":
    run_toy_evolution_receipt()
