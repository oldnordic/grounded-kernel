"""Tests for Topological ContextGraph, Thread Archival, and Tiered Budgeting (src/grounded_kernel/context_graph.py).

Verifies fail-first behaviors:
1. ContextGraph builds structured DAG of nodes (decisions, symbols, receipts) with typed edges.
2. ContextGraph manages named Threads (OPEN, RESOLVED, ARCHIVED).
3. Tiered Budget Compiler enforces strict token limits across Tier 0 (Invariants), Tier 1 (Active Path), Tier 2 (Paged Working Set), Tier 3 (Headroom).
4. Microcompaction / Topological Pruning replaces verbose raw receipts with L0/L1 structural cards without loss of provenance.
5. Thread closure writes full execution trace durably to disk (SQLite/JSONL) and collapses the thread in context to a 1-line summary edge.
6. Demand paging (recall_thread / investigate_node) walks the graph route deterministically without vector databases.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

# Will be implemented in src/grounded_kernel/context_graph.py
from grounded_kernel.context_graph import (
    ContextEdge,
    ContextGraph,
    ContextNode,
    Thread,
    ThreadStatus,
)


class TestContextGraphStructure(unittest.TestCase):
    def setUp(self):
        self.cg = ContextGraph(session_id="test-session")

    def test_add_nodes_and_typed_edges(self):
        n1 = self.cg.add_node(
            node_id="sym-gdn",
            kind="symbol",
            label="GDN::step_conv1d",
            payload={"file": "kernel.py", "line": 42},
        )
        n2 = self.cg.add_node(
            node_id="dec-1",
            kind="decision",
            label="Fix conv1d cache off-by-one indexing",
            payload={"reason": "State was not advancing"},
        )
        n3 = self.cg.add_node(
            node_id="rec-1",
            kind="receipt",
            label="pytest tests/test_conv1d.py passed",
            payload={"receipt_id": "0x8a", "exit_code": 0, "stdout": "16 passed in 0.02s"},
        )

        edge1 = self.cg.add_edge(from_node="dec-1", to_node="sym-gdn", relation="modifies")
        edge2 = self.cg.add_edge(from_node="rec-1", to_node="dec-1", relation="verifies")

        self.assertEqual(len(self.cg.nodes), 3)
        self.assertEqual(len(self.cg.edges), 2)
        self.assertEqual(self.cg.get_node("sym-gdn").kind, "symbol")
        self.assertEqual(edge1.relation, "modifies")
        self.assertEqual(edge2.relation, "verifies")

    def test_prevent_duplicate_nodes(self):
        self.cg.add_node("n1", kind="decision", label="Decision 1")
        with self.assertRaises(ValueError):
            self.cg.add_node("n1", kind="decision", label="Duplicate")


class TestThreadManagementAndArchival(unittest.TestCase):
    def setUp(self):
        self.cg = ContextGraph(session_id="thread-test")

    def test_open_and_switch_threads(self):
        t1 = self.cg.open_thread(
            thread_id="t-conv1d",
            title="Fix conv1d cache bug",
            invariants=["Conv1d state must advance per token"],
        )
        self.assertEqual(self.cg.active_thread_id, "t-conv1d")
        self.assertEqual(t1.status, ThreadStatus.OPEN)

        # Add node to active thread
        self.cg.add_node("n-step", kind="action", label="Inspect kernel.py", thread_id="t-conv1d")
        self.assertIn("n-step", t1.node_ids)

    def test_close_thread_and_archive_to_disk(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "threads_archive.db"

            t1 = self.cg.open_thread(
                thread_id="t-cache",
                title="Cache alignment investigation",
                invariants=["Zero data loss on cache sync"],
            )
            self.cg.add_node(
                "n-audit",
                kind="receipt",
                label="Audit pass",
                payload={"exit_code": 0, "stdout": "All tests green"},
                thread_id="t-cache",
            )

            # Close and archive
            summary_card = self.cg.close_thread(
                thread_id="t-cache",
                summary="Verified cache alignment, 1 receipt, tests green",
                archive_db_path=str(db_path),
            )

            self.assertEqual(t1.status, ThreadStatus.ARCHIVED)
            self.assertIn("Verified cache alignment", summary_card)
            self.assertTrue(db_path.exists())

            # Demand page / recall thread from archive
            recalled = self.cg.recall_thread(thread_id="t-cache", archive_db_path=str(db_path))
            self.assertEqual(recalled.thread_id, "t-cache")
            self.assertEqual(recalled.title, "Cache alignment investigation")
            self.assertIn("n-audit", recalled.node_ids)


class TestTieredBudgetCompiler(unittest.TestCase):
    def setUp(self):
        self.cg = ContextGraph(session_id="budget-test")

    def test_compile_tiered_context_within_budget(self):
        self.cg.set_root_invariants(["Verify before claiming done", "No fake stubs"])

        t1 = self.cg.open_thread(thread_id="t-main", title="Task 1: Bug fix")
        self.cg.add_node(
            "n-1",
            kind="decision",
            label="Patch lines 40-50",
            payload={"diff": "+ x = 1\n- x = 0"},
            thread_id="t-main",
        )
        self.cg.add_node(
            "n-2",
            kind="receipt",
            label="Cargo test passed",
            payload={"exit_code": 0, "stdout": "test result: ok. 12 passed"},
            thread_id="t-main",
        )

        compiled = self.cg.compile_context(max_tokens=2048)

        self.assertIn("TIER 0: ROOT INVARIANTS", compiled)
        self.assertIn("Verify before claiming done", compiled)
        self.assertIn("TIER 1: ACTIVE THREAD", compiled)
        self.assertIn("Task 1: Bug fix", compiled)
        self.assertIn("TIER 2: WORKING SET", compiled)
        self.assertIn("Cargo test passed", compiled)

    def test_topological_pruning_on_budget_overflow(self):
        # Flood Tier 2 with large payload
        self.cg.set_root_invariants(["Invariant 1"])
        t1 = self.cg.open_thread(thread_id="t-flood", title="Flood test")

        large_output = "A" * 5000  # huge stdout
        self.cg.add_node(
            "n-huge",
            kind="receipt",
            label="Raw heavy command output",
            payload={"exit_code": 0, "stdout": large_output},
            thread_id="t-flood",
        )

        # Compile with a strict budget of 400 tokens
        compiled = self.cg.compile_context(max_tokens=400)

        # Huge raw output must be pruned to L0/L1 card, not raw 5000 chars
        self.assertNotIn("A" * 500, compiled)
        self.assertIn("[receipt:n-huge", compiled)
        self.assertIn("Raw heavy command output", compiled)



    def test_inspect_node_demand_paging(self):
        # Create a node with a large L2 payload
        self.cg.add_node(
            "rec-heavy",
            kind="receipt",
            label="pytest verbose output",
            payload={"exit_code": 0, "stdout": "PASSED test_1\nPASSED test_2\n" * 50},
        )
        
        # When compiled under tight budget, it is an L0 card
        compiled = self.cg.compile_context(max_tokens=200)
        self.assertNotIn("PASSED test_1", compiled)
        self.assertIn("[receipt:rec-heavy", compiled)
        
        # Calling inspect_node returns the full L2 payload on demand
        node_detail = self.cg.inspect_node("rec-heavy")
        self.assertEqual(node_detail["node_id"], "rec-heavy")
        self.assertIn("PASSED test_1", node_detail["payload"]["stdout"])


class TestMultiAgentSubthreadMerging(unittest.TestCase):
    def setUp(self):
        self.parent_cg = ContextGraph(session_id="parent-session")
        self.child_cg = ContextGraph(session_id="child-session")

    def test_export_and_merge_subthread(self):
        # 1. Parent opens main thread
        parent_t = self.parent_cg.open_thread("t-main", "Main Feature Thread")
        self.parent_cg.add_node("p-node-1", "action", "Parent initial step", thread_id="t-main")

        # 2. Child opens subthread, adds nodes and edges
        child_t = self.child_cg.open_thread("t-sub-auth", "Subtask: Auth Token Verification")
        self.child_cg.add_node("c-sym-1", "symbol", "auth::verify_jwt", thread_id="t-sub-auth")
        self.child_cg.add_node(
            "c-rec-1",
            "receipt",
            "cargo test auth passed",
            payload={"exit_code": 0, "receipt_id": "rec-jwt-01"},
            thread_id="t-sub-auth",
        )
        self.child_cg.add_edge("c-rec-1", "c-sym-1", "verifies")
        self.child_cg.close_thread("t-sub-auth", "JWT verification green")

        # 3. Export subthread from child
        subthread_data = self.child_cg.export_subthread("t-sub-auth")
        self.assertEqual(subthread_data["thread_id"], "t-sub-auth")
        self.assertEqual(len(subthread_data["nodes"]), 2)
        self.assertEqual(len(subthread_data["edges"]), 1)

        # 4. Merge subthread into parent
        merged_thread = self.parent_cg.merge_subthread(subthread_data, parent_thread_id="t-main")
        self.assertEqual(merged_thread.thread_id, "t-sub-auth")
        self.assertIn("c-sym-1", self.parent_cg.nodes)
        self.assertIn("c-rec-1", self.parent_cg.nodes)

        # Cross-thread edge should exist linking child lead node to parent node
        cross_edges = [e for e in self.parent_cg.edges if e.relation == "subtask_of"]
        self.assertEqual(len(cross_edges), 1)
        self.assertEqual(cross_edges[0].from_node, "c-rec-1")
        self.assertEqual(cross_edges[0].to_node, "p-node-1")

        # 5. Compiled parent context includes both active thread and collapsed subthread summary card
        compiled = self.parent_cg.compile_context(max_tokens=2000)
        self.assertIn("Main Feature Thread", compiled)
        self.assertIn("Subtask: Auth Token Verification", compiled)
        self.assertIn("JWT verification green", compiled)

        # Child node is demand-pageable with full fidelity via inspect_node
        node_detail = self.parent_cg.inspect_node("c-sym-1")
        self.assertEqual(node_detail["label"], "auth::verify_jwt")
        self.assertEqual(node_detail["thread_id"], "t-sub-auth")


    def test_archive_rejected_subthread_isolates_from_working_set(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "threads_archive.db"

            # Child creates a flawed subthread
            self.child_cg.open_thread("t-sub-broken", "Subtask: Broken refactor")
            self.child_cg.add_node("c-bad-1", "action", "Unverified edit", thread_id="t-sub-broken")
            subthread_data = self.child_cg.export_subthread("t-sub-broken")

            # Parent rejects child subthread
            self.parent_cg.archive_rejected_subthread(
                subthread_data,
                reason="Verification failed receipt rerun",
                archive_db_path=str(db_path),
            )

            # Node should NOT exist in parent active memory
            self.assertNotIn("c-bad-1", self.parent_cg.nodes)

            # But is preserved in SQLite archive
            recalled = self.parent_cg.recall_thread("t-sub-broken", archive_db_path=str(db_path))
            self.assertEqual(recalled.status, ThreadStatus.REJECTED)
            self.assertIn("REJECTED: Verification failed", recalled.summary)


if __name__ == "__main__":
    unittest.main()

