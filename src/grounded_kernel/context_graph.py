"""Topological Context Graph, Thread Archival, and Tiered Budgeting.

Implements structural memory & context compilation for GKH:
1. ContextGraph: in-memory DAG of ideas, decisions, symbols, and receipts with typed edges.
2. Thread Management: tracks open, resolved, and archived threads.
3. Tiered Budget Allocation:
   - Tier 0: Root & Invariants (fixed, non-negotiables)
   - Tier 1: Active Thread Mind-Map (open tasks, active hypotheses)
   - Tier 2: Working Set (recent / high-weight nodes + command receipts)
   - Tier 3: Output Headroom (reserved for generation)
4. Microcompaction & Topological Pruning:
   - If Tier 2 exceeds budget, heavy raw stdout / payload text is pruned to structured L0/L1 cards.
5. Lossless SQLite Thread Archival:
   - Closed threads serialize full execution traces to SQLite, leaving a 1-line summary edge in context.
   - Any archived thread can be demand-paged via `recall_thread()` without blackbox vector search.
"""

from __future__ import annotations

import enum
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


class ThreadStatus(enum.Enum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    ARCHIVED = "ARCHIVED"
    REJECTED = "REJECTED"


class TaskLedgerStepStatus(enum.Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


@dataclass
class TaskLedgerStep:
    name: str
    description: str
    status: TaskLedgerStepStatus = TaskLedgerStepStatus.PENDING
    detail: Optional[str] = None


class MechanicalTaskLedger:
    """Deterministic, receipt-driven task ledger for GKH.

    Updates task states strictly from CommandReceipt execution facts,
    never from LLM prose self-reporting.
    """

    def __init__(self, target_files: Optional[List[str]] = None, verify_cmd: Optional[str] = None):
        self.target_files = list(target_files or [])
        self._explicit_verify_cmd = bool(verify_cmd)
        self.verify_cmd = verify_cmd or "cargo test"
        targets_desc = f" ({', '.join(self.target_files)})" if self.target_files else ""
        self.steps: List[TaskLedgerStep] = [
            TaskLedgerStep("inspect_target", f"Inspect target{targets_desc}"),
            TaskLedgerStep("apply_patch", "Apply code changes"),
            TaskLedgerStep("verify_gate", f"Verify with {self.verify_cmd}"),
        ]

    def process_receipt(self, receipt: Any) -> None:
        """Updates ledger step statuses mechanically from a CommandReceipt or verb call."""
        if receipt is None:
            return
        
        # Extract command representation
        if hasattr(receipt, "argv") and receipt.argv:
            cmd = " ".join(str(a) for a in receipt.argv)
        else:
            cmd = getattr(receipt, "cmd", "") or str(receipt)

        # Extract returncode / exit_code
        exit_code = getattr(receipt, "returncode", getattr(receipt, "exit_code", 0))

        def norm_path(value: str) -> str:
            return value.strip().strip("'\"").removeprefix("./")

        targets = {norm_path(p) for p in self.target_files}
        argv_paths = {norm_path(str(a)) for a in getattr(receipt, "argv", ()) if isinstance(a, (str, bytes))}
        cmd_mentions_target = not targets or bool(targets & argv_paths) or any(t in cmd for t in targets)

        # 1. Inspect step
        if cmd_mentions_target and any(v in cmd for v in ("read ", "k.read", "k.investigate", "k.search", "cat ", "grep ", "head ", "tail ")):
            if self.steps[0].status != TaskLedgerStepStatus.DONE:
                self.steps[0].status = TaskLedgerStepStatus.DONE
                if self.steps[1].status == TaskLedgerStepStatus.PENDING:
                    self.steps[1].status = TaskLedgerStepStatus.IN_PROGRESS

        # 2. Apply patch step
        if cmd_mentions_target and any(v in cmd for v in ("edit ", "patch ", "k.patch", "k.edit", "k.write", "git apply")):
            if exit_code == 0:
                self.steps[1].status = TaskLedgerStepStatus.DONE
                if self.steps[2].status == TaskLedgerStepStatus.PENDING:
                    self.steps[2].status = TaskLedgerStepStatus.IN_PROGRESS

        # 3. Verify step
        verify_keywords = ("cargo test", "pytest", "cargo check", "k.verify", "k.ci")
        if self.verify_cmd and self.verify_cmd in cmd:
            if exit_code == 0:
                self.steps[2].status = TaskLedgerStepStatus.DONE
        elif not self._explicit_verify_cmd and any(kw in cmd for kw in verify_keywords):
            if exit_code == 0:
                self.steps[2].status = TaskLedgerStepStatus.DONE

    def is_ready_for_done(self) -> bool:
        return self.steps[2].status == TaskLedgerStepStatus.DONE

    def check_done_validity(self) -> tuple[bool, str]:
        if self.steps[2].status != TaskLedgerStepStatus.DONE:
            return (
                False,
                f"Verification gate has not succeeded (step '{self.steps[2].description}' is {self.steps[2].status.value}). "
                f"Run '{self.verify_cmd}' to verify before claiming DONE."
            )
        return True, "All ledger steps verified complete."

    def render_status_card(self) -> str:
        lines = ["[GCOT ACTIVE TASK LEDGER]"]
        for idx, step in enumerate(self.steps, start=1):
            mark = "x" if step.status == TaskLedgerStepStatus.DONE else " "
            status_suffix = f" ({step.status.value})" if step.status == TaskLedgerStepStatus.IN_PROGRESS else ""
            lines.append(f"[{mark}] Step {idx}: {step.description}{status_suffix}")

        # Current focus / steer
        if self.steps[0].status != TaskLedgerStepStatus.DONE:
            steer = f"Next focus: {self.steps[0].description}."
        elif self.steps[1].status != TaskLedgerStepStatus.DONE:
            steer = f"Step 1 verified. Next focus: {self.steps[1].description}."
        elif self.steps[2].status != TaskLedgerStepStatus.DONE:
            steer = f"Code edits completed. Next focus: Run verification gate ({self.verify_cmd})."
        else:
            steer = "All steps verified green. Ready to output DONE."

        lines.append(f"Steer: {steer}")
        return "\n".join(lines)




@dataclass
class ContextNode:
    node_id: str
    kind: str  # "decision", "symbol", "receipt", "hypothesis", "action"
    label: str
    payload: Dict[str, Any] = field(default_factory=dict)
    thread_id: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def estimated_tokens(self) -> int:
        text_repr = f"{self.kind}:{self.label} {json.dumps(self.payload)}"
        return max(1, len(text_repr) // 4)

    def to_l0_card(self) -> str:
        receipt_meta = ""
        if "exit_code" in self.payload:
            receipt_meta = f" [exit:{self.payload['exit_code']}]"
        return f"[{self.kind}:{self.node_id}] {self.label}{receipt_meta}"


@dataclass
class ContextEdge:
    from_node: str
    to_node: str
    relation: str  # "depends_on", "modifies", "verifies", "refutes", "subtask_of"
    weight: float = 1.0


@dataclass
class Thread:
    thread_id: str
    title: str
    status: ThreadStatus = ThreadStatus.OPEN
    invariants: List[str] = field(default_factory=list)
    node_ids: List[str] = field(default_factory=list)
    summary: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    closed_at: Optional[str] = None

    def to_summary_card(self) -> str:
        status_str = self.status.value
        summary_text = self.summary or "No summary recorded."
        return f"[Thread:{self.thread_id} ({status_str})] {self.title} -> {summary_text}"


class ContextGraph:
    def __init__(self, session_id: str = "default"):
        self.session_id = session_id
        self.nodes: Dict[str, ContextNode] = {}
        self.edges: List[ContextEdge] = []
        self.threads: Dict[str, Thread] = {}
        self.active_thread_id: Optional[str] = None
        self.root_invariants: List[str] = []

    def set_root_invariants(self, invariants: List[str]) -> None:
        self.root_invariants = list(invariants)

    def add_node(
        self,
        node_id: str,
        kind: str,
        label: str,
        payload: Optional[Dict[str, Any]] = None,
        thread_id: Optional[str] = None,
    ) -> ContextNode:
        if node_id in self.nodes:
            raise ValueError(f'Node with id "{node_id}" already exists')

        tid = thread_id or self.active_thread_id
        node = ContextNode(
            node_id=node_id,
            kind=kind,
            label=label,
            payload=payload or {},
            thread_id=tid,
        )
        self.nodes[node_id] = node

        if tid and tid in self.threads:
            self.threads[tid].node_ids.append(node_id)

        return node

    def get_node(self, node_id: str) -> Optional[ContextNode]:
        return self.nodes.get(node_id)

    def inspect_node(self, node_id: str, archive_db_path: Optional[str] = None) -> Dict[str, Any]:
        """Demand-pages full L2 fidelity details of a specific node."""
        node = self.nodes.get(node_id)
        if node is not None:
            return {
                "node_id": node.node_id,
                "kind": node.kind,
                "label": node.label,
                "payload": node.payload,
                "thread_id": node.thread_id,
                "created_at": node.created_at,
            }

        # Check SQLite archive if not in memory
        if archive_db_path and Path(archive_db_path).exists():
            with closing(sqlite3.connect(archive_db_path)) as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT node_id, thread_id, kind, label, payload, created_at "
                    "FROM thread_nodes_archive WHERE node_id = ?",
                    (node_id,),
                )
                row = cur.fetchone()
                if row:
                    nid, tid, kind, label, payload_json, created_at = row
                    payload = json.loads(payload_json)
                    # Cache in memory
                    self.nodes[nid] = ContextNode(
                        node_id=nid,
                        kind=kind,
                        label=label,
                        payload=payload,
                        thread_id=tid,
                        created_at=created_at,
                    )
                    return {
                        "node_id": nid,
                        "kind": kind,
                        "label": label,
                        "payload": payload,
                        "thread_id": tid,
                        "created_at": created_at,
                    }

        raise ValueError(f'Node "{node_id}" not found in memory or archive')

    def add_edge(self, from_node: str, to_node: str, relation: str, weight: float = 1.0) -> ContextEdge:
        if from_node not in self.nodes:
            raise ValueError(f'Source node "{from_node}" does not exist')
        if to_node not in self.nodes:
            raise ValueError(f'Target node "{to_node}" does not exist')

        edge = ContextEdge(from_node=from_node, to_node=to_node, relation=relation, weight=weight)
        self.edges.append(edge)
        return edge

    def open_thread(self, thread_id: str, title: str, invariants: Optional[List[str]] = None) -> Thread:
        thread = Thread(
            thread_id=thread_id,
            title=title,
            status=ThreadStatus.OPEN,
            invariants=invariants or [],
        )
        self.threads[thread_id] = thread
        self.active_thread_id = thread_id
        return thread

    def close_thread(
        self,
        thread_id: str,
        summary: str,
        archive_db_path: Optional[str] = None,
    ) -> str:
        if thread_id not in self.threads:
            raise ValueError(f'Thread "{thread_id}" not found')

        thread = self.threads[thread_id]
        thread.status = ThreadStatus.ARCHIVED
        thread.summary = summary
        thread.closed_at = datetime.now(timezone.utc).isoformat()

        if archive_db_path:
            self._archive_thread_to_sqlite(thread, archive_db_path)

        if self.active_thread_id == thread_id:
            self.active_thread_id = None

        return thread.to_summary_card()

    def recall_thread(self, thread_id: str, archive_db_path: Optional[str] = None) -> Thread:
        if thread_id in self.threads:
            return self.threads[thread_id]

        if archive_db_path:
            thread = self._load_thread_from_sqlite(thread_id, archive_db_path)
            if thread:
                self.threads[thread_id] = thread
                return thread

        raise ValueError(f'Thread "{thread_id}" not found in memory or archive')

    def export_subthread(self, thread_id: str) -> Dict[str, Any]:
        """Serialize an entire subthread DAG into an exportable payload."""
        if thread_id not in self.threads:
            raise ValueError(f'Thread "{thread_id}" not found')
        thread = self.threads[thread_id]
        nodes_data = []
        for nid in thread.node_ids:
            node = self.nodes.get(nid)
            if node:
                nodes_data.append({
                    "node_id": node.node_id,
                    "kind": node.kind,
                    "label": node.label,
                    "payload": node.payload,
                    "thread_id": node.thread_id,
                    "created_at": node.created_at,
                })
        edges_data = []
        node_id_set = set(thread.node_ids)
        for edge in self.edges:
            if edge.from_node in node_id_set and edge.to_node in node_id_set:
                edges_data.append({
                    "from_node": edge.from_node,
                    "to_node": edge.to_node,
                    "relation": edge.relation,
                    "weight": edge.weight,
                })
        return {
            "thread_id": thread.thread_id,
            "title": thread.title,
            "status": thread.status.value,
            "invariants": thread.invariants,
            "node_ids": thread.node_ids,
            "summary": thread.summary,
            "created_at": thread.created_at,
            "closed_at": thread.closed_at,
            "nodes": nodes_data,
            "edges": edges_data,
        }

    def merge_subthread(self, subthread_data: Dict[str, Any], parent_thread_id: Optional[str] = None) -> Thread:
        """Atomically merge a child subthread DAG into this ContextGraph."""
        tid = subthread_data["thread_id"]
        status_str = subthread_data.get("status", "RESOLVED")
        status = ThreadStatus(status_str) if status_str in ThreadStatus._value2member_map_ else ThreadStatus.RESOLVED

        thread = Thread(
            thread_id=tid,
            title=subthread_data.get("title", f"Subthread {tid}"),
            status=status,
            invariants=subthread_data.get("invariants", []),
            node_ids=list(subthread_data.get("node_ids", [])),
            summary=subthread_data.get("summary"),
            created_at=subthread_data.get("created_at", datetime.now(timezone.utc).isoformat()),
            closed_at=subthread_data.get("closed_at"),
        )
        self.threads[tid] = thread

        for nd in subthread_data.get("nodes", []):
            nid = nd["node_id"]
            node = ContextNode(
                node_id=nid,
                kind=nd.get("kind", "action"),
                label=nd.get("label", ""),
                payload=nd.get("payload", {}),
                thread_id=tid,
                created_at=nd.get("created_at", datetime.now(timezone.utc).isoformat()),
            )
            self.nodes[nid] = node

        for ed in subthread_data.get("edges", []):
            if ed["from_node"] in self.nodes and ed["to_node"] in self.nodes:
                self.edges.append(ContextEdge(
                    from_node=ed["from_node"],
                    to_node=ed["to_node"],
                    relation=ed.get("relation", "subtask_of"),
                    weight=ed.get("weight", 1.0),
                ))

        # If parent_thread_id is given, create cross-thread link if possible
        ptid = parent_thread_id or self.active_thread_id
        if ptid and ptid in self.threads:
            parent_thread = self.threads[ptid]
            if thread.node_ids and parent_thread.node_ids:
                child_lead = thread.node_ids[-1]
                parent_lead = parent_thread.node_ids[-1]
                if child_lead in self.nodes and parent_lead in self.nodes:
                    self.edges.append(ContextEdge(
                        from_node=child_lead,
                        to_node=parent_lead,
                        relation="subtask_of",
                        weight=1.0,
                    ))

        return thread

    def archive_rejected_subthread(
        self,
        subthread_data: Dict[str, Any],
        reason: str,
        archive_db_path: Optional[str] = None,
    ) -> None:
        """Isolate a rejected child subthread directly into SQLite archive."""
        tid = subthread_data["thread_id"]
        thread = Thread(
            thread_id=tid,
            title=subthread_data.get("title", f"Subthread {tid}"),
            status=ThreadStatus.REJECTED,
            invariants=subthread_data.get("invariants", []),
            node_ids=list(subthread_data.get("node_ids", [])),
            summary=f"REJECTED: {reason}",
            created_at=subthread_data.get("created_at", datetime.now(timezone.utc).isoformat()),
            closed_at=datetime.now(timezone.utc).isoformat(),
        )
        # Register nodes temporarily for serialization if db path exists
        if archive_db_path:
            for nd in subthread_data.get("nodes", []):
                nid = nd["node_id"]
                self.nodes[nid] = ContextNode(
                    node_id=nid,
                    kind=nd.get("kind", "action"),
                    label=nd.get("label", ""),
                    payload=nd.get("payload", {}),
                    thread_id=tid,
                    created_at=nd.get("created_at", datetime.now(timezone.utc).isoformat()),
                )
            self._archive_thread_to_sqlite(thread, archive_db_path)
            # Remove from in-memory working nodes to prevent contamination
            for nd in subthread_data.get("nodes", []):
                self.nodes.pop(nd["node_id"], None)


    def _archive_thread_to_sqlite(self, thread: Thread, db_path: str) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(db_path)) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS threads_archive (
                        thread_id TEXT PRIMARY KEY,
                        session_id TEXT,
                        title TEXT,
                        status TEXT,
                        summary TEXT,
                        invariants TEXT,
                        node_ids TEXT,
                        created_at TEXT,
                        closed_at TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS thread_nodes_archive (
                        node_id TEXT PRIMARY KEY,
                        thread_id TEXT,
                        kind TEXT,
                        label TEXT,
                        payload TEXT,
                        created_at TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO threads_archive
                    (thread_id, session_id, title, status, summary, invariants, node_ids, created_at, closed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        thread.thread_id,
                        self.session_id,
                        thread.title,
                        thread.status.value,
                        thread.summary,
                        json.dumps(thread.invariants),
                        json.dumps(thread.node_ids),
                        thread.created_at,
                        thread.closed_at,
                    ),
                )

                for nid in thread.node_ids:
                    node = self.nodes.get(nid)
                    if node:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO thread_nodes_archive
                            (node_id, thread_id, kind, label, payload, created_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                node.node_id,
                                thread.thread_id,
                                node.kind,
                                node.label,
                                json.dumps(node.payload),
                                node.created_at,
                            ),
                        )

    def _load_thread_from_sqlite(self, thread_id: str, db_path: str) -> Optional[Thread]:
        if not Path(db_path).exists():
            return None

        with closing(sqlite3.connect(db_path)) as conn:
            try:
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT thread_id, title, status, summary, invariants, node_ids, created_at, closed_at
                    FROM threads_archive WHERE thread_id = ?
                    """,
                    (thread_id,),
                )
                row = cur.fetchone()
                if not row:
                    return None

                tid, title, status, summary, inv_json, node_ids_json, created_at, closed_at = row
                node_ids = json.loads(node_ids_json)

                # Load nodes into memory graph
                cur.execute(
                    """
                    SELECT node_id, kind, label, payload, created_at
                    FROM thread_nodes_archive WHERE thread_id = ?
                    """,
                    (thread_id,),
                )
                for n_row in cur.fetchall():
                    nid, kind, label, payload_json, n_created = n_row
                    if nid not in self.nodes:
                        self.nodes[nid] = ContextNode(
                            node_id=nid,
                            kind=kind,
                            label=label,
                            payload=json.loads(payload_json),
                            thread_id=tid,
                            created_at=n_created,
                        )

                return Thread(
                    thread_id=tid,
                    title=title,
                    status=ThreadStatus(status),
                    summary=summary,
                    invariants=json.loads(inv_json),
                    node_ids=node_ids,
                    created_at=created_at,
                    closed_at=closed_at,
                )
            except (sqlite3.OperationalError, sqlite3.DatabaseError):
                return None

    def compile_context(self, max_tokens: int = 4096) -> str:
        # Tier 0: Invariants
        tier0_lines = ["[TIER 0: ROOT INVARIANTS]"]
        for inv in self.root_invariants:
            tier0_lines.append(f"- {inv}")

        # Tier 1: Active Thread & Open Items
        tier1_lines = ["[TIER 1: ACTIVE THREAD & MIND-MAP]"]
        active_thread = self.threads.get(self.active_thread_id) if self.active_thread_id else None
        if active_thread:
            tier1_lines.append(f"Active Thread: {active_thread.title} ({active_thread.thread_id})")
            for inv in active_thread.invariants:
                tier1_lines.append(f"  - Invariant: {inv}")
        else:
            tier1_lines.append("No active thread.")

        # Show archived/resolved subthreads as 1-line summary cards
        for tid, t in self.threads.items():
            if tid != self.active_thread_id and t.status in (ThreadStatus.ARCHIVED, ThreadStatus.RESOLVED):
                tier1_lines.append(f"  {t.to_summary_card()}")


        # Tier 2: Working Set / Receipts
        tier2_lines = ["[TIER 2: WORKING SET & OBSERVATIONS]"]
        active_nodes = []
        if active_thread:
            active_nodes = [self.nodes[nid] for nid in active_thread.node_ids if nid in self.nodes]
        else:
            active_nodes = list(self.nodes.values())

        # Determine budget remaining for Tier 2
        tier0_text = "\n".join(tier0_lines)
        tier1_text = "\n".join(tier1_lines)
        used_so_far = (len(tier0_text) + len(tier1_text)) // 4
        tier2_budget = max(100, max_tokens - used_so_far - 200)

        current_tier2_size = sum(n.estimated_tokens() for n in active_nodes)

        if current_tier2_size <= tier2_budget:
            # Full L2 fidelity fits
            for n in active_nodes:
                tier2_lines.append(f"• [{n.kind}:{n.node_id}] {n.label}")
                if n.payload:
                    tier2_lines.append(f"  Payload: {json.dumps(n.payload)}")
        else:
            # Prune to L0 structural cards
            for n in active_nodes:
                tier2_lines.append(f"• {n.to_l0_card()}")

        return "\n\n".join([tier0_text, tier1_text, "\n".join(tier2_lines)])
