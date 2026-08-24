"""Graph-mapped cold store for trajectory context management.

Stores compacted trajectory execution history as a small per-trajectory graph
of typed nodes (file, symbol, command, patch, observation, error) and typed
causal/structural relations (searched->found, read->patched, exec->produced_output,
patch->tested_by, error->caused_retry).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple


@dataclass
class ColdStoreNode:
    id: str
    node_type: str  # "file", "symbol", "command", "patch", "observation", "error"
    name: str
    content: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "node_type": self.node_type,
            "name": self.name,
            "content": self.content,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }


@dataclass
class ColdStoreEdge:
    source_id: str
    target_id: str
    relation_type: str  # "searched", "found", "read", "patched", "produced_output", "produced_error", "tested_by", "caused_retry", "read_to_patch", "touches_file", "contains_error"
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation_type": self.relation_type,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }


class ColdStore:
    """Per-trajectory graph cold store for compacted context."""

    def __init__(self) -> None:
        self.nodes: Dict[str, ColdStoreNode] = {}
        self.edges: List[ColdStoreEdge] = []
        self._out_edges: Dict[str, List[ColdStoreEdge]] = {}
        self._in_edges: Dict[str, List[ColdStoreEdge]] = {}
        self._last_patch_node_id: Optional[str] = None
        self._last_error_node_id: Optional[str] = None
        self._last_read_by_file: Dict[str, str] = {}

    def add_node(
        self,
        id: str,
        node_type: str,
        name: str,
        content: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ColdStoreNode:
        if id in self.nodes:
            node = self.nodes[id]
            if content and not node.content:
                node.content = content
            if metadata:
                node.metadata.update(metadata)
            return node

        node = ColdStoreNode(
            id=id,
            node_type=node_type,
            name=name,
            content=content,
            metadata=dict(metadata or {}),
        )
        self.nodes[id] = node
        if id not in self._out_edges:
            self._out_edges[id] = []
        if id not in self._in_edges:
            self._in_edges[id] = []
        return node

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation_type: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ColdStoreEdge:
        for existing in self._out_edges.get(source_id, []):
            if existing.target_id == target_id and existing.relation_type == relation_type:
                if metadata:
                    existing.metadata.update(metadata)
                return existing
        edge = ColdStoreEdge(
            source_id=source_id,
            target_id=target_id,
            relation_type=relation_type,
            metadata=dict(metadata or {}),
        )
        self.edges.append(edge)
        self._out_edges.setdefault(source_id, []).append(edge)
        self._in_edges.setdefault(target_id, []).append(edge)
        return edge

    def get_neighborhood(self, node_id: str) -> Dict[str, Any]:
        """Returns 1-hop neighborhood of a node with typed edge labels and connected nodes."""
        node = self.nodes.get(node_id)
        if not node:
            return {}

        out_edges_data = []
        for e in self._out_edges.get(node_id, []):
            target_node = self.nodes.get(e.target_id)
            out_edges_data.append({
                "relation": e.relation_type,
                "target_id": e.target_id,
                "target_name": target_node.name if target_node else e.target_id,
                "target_type": target_node.node_type if target_node else "unknown",
                "metadata": e.metadata,
            })

        in_edges_data = []
        for e in self._in_edges.get(node_id, []):
            source_node = self.nodes.get(e.source_id)
            in_edges_data.append({
                "relation": e.relation_type,
                "source_id": e.source_id,
                "source_name": source_node.name if source_node else e.source_id,
                "source_type": source_node.node_type if source_node else "unknown",
                "metadata": e.metadata,
            })

        return {
            "node": node.to_dict(),
            "out_edges": out_edges_data,
            "in_edges": in_edges_data,
        }

    def query(self, query_str: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Node-first retrieval over the graph cold store."""
        q = query_str.strip().lower()
        if not q:
            return []

        matched_node_ids: List[Tuple[str, int]] = []

        touching_match = re.search(r"patches\s+(?:touching|for|on)\s+([a-zA-Z0-9_\-\./]+)", q)
        errors_turn_match = re.search(r"errors\s+from\s+turn\s+(\d+)", q)
        exec_prod_match = bool(re.search(r"what\s+did\s+(?:the\s+)?(?:last\s+)?exec\s+produce", q) or ("exec" in q and "produce" in q))

        target_file_filter = touching_match.group(1).lower() if touching_match else None
        turn_filter = int(errors_turn_match.group(1)) if errors_turn_match else None

        valid_node_types = {"file", "symbol", "command", "patch", "observation", "error"}

        for node_id, node in self.nodes.items():
            score = 0
            n_name = node.name.lower()
            n_type = node.node_type.lower()
            n_content = node.content.lower()

            if target_file_filter:
                if node.node_type == "patch":
                    neighbors = self.get_neighborhood(node_id)
                    connected_names = [e["target_name"].lower() for e in neighbors["out_edges"]] + [e["source_name"].lower() for e in neighbors["in_edges"]]
                    if any(target_file_filter in c_name for c_name in connected_names) or target_file_filter in n_content or target_file_filter in n_name:
                        score = max(score, 100)
                if score > 0:
                    matched_node_ids.append((node_id, score))
                continue

            if turn_filter is not None:
                if node.node_type == "error" and node.metadata.get("turn") == turn_filter:
                    score = max(score, 100)
                if score > 0:
                    matched_node_ids.append((node_id, score))
                continue

            if exec_prod_match:
                if node.node_type == "observation" and ("exec" in n_name or "exec" in n_content):
                    score = max(score, 100)
                if score > 0:
                    matched_node_ids.append((node_id, score))
                continue

            if q == n_name or q == node_id.lower():
                score = max(score, 90)
            elif q in n_name:
                score = max(score, 70)

            if q in valid_node_types and n_type == q:
                score = max(score, 60)
            elif any(t in q.split() for t in valid_node_types if t == n_type):
                score = max(score, 50)

            for e in self._out_edges.get(node_id, []) + self._in_edges.get(node_id, []):
                if e.relation_type.lower() in q:
                    score = max(score, 55)

            if score == 0 and q in n_content:
                score = 30
            elif score == 0:
                try:
                    if re.search(q, n_content, re.IGNORECASE):
                        score = 25
                except re.error:
                    pass

            if score > 0:
                matched_node_ids.append((node_id, score))

        matched_node_ids.sort(key=lambda x: (x[1], self.nodes[x[0]].created_at), reverse=True)

        results = []
        seen = set()
        for node_id, _ in matched_node_ids:
            if node_id in seen:
                continue
            seen.add(node_id)
            results.append(self.get_neighborhood(node_id))
            if len(results) >= limit:
                break

        return results

    def record_turn(self, assistant_content: str, user_content: str, turn: int) -> None:
        """Parses assistant actions and user observation and stores typed graph entities."""
        code_blocks = re.findall(r"```python\s*([\s\S]*?)\s*```", assistant_content)
        cmd_text = code_blocks[0].strip() if code_blocks else assistant_content[:200].strip()

        cmd_node_id = f"cmd:turn_{turn}"
        cmd_node = self.add_node(
            id=cmd_node_id,
            node_type="command",
            name=f"Turn {turn} Code",
            content=cmd_text,
            metadata={"turn": turn},
        )

        data = None
        try:
            data = json.loads(user_content)
        except Exception:
            if "{" in user_content and "}" in user_content:
                start_idx = user_content.find("{")
                end_idx = user_content.rfind("}")
                if end_idx > start_idx:
                    try:
                        data = json.loads(user_content[start_idx : end_idx + 1])
                    except Exception:
                        pass

        obs_node_id = f"obs:turn_{turn}"
        obs_node = self.add_node(
            id=obs_node_id,
            node_type="observation",
            name=f"Turn {turn} Observation",
            content=user_content[:1500],
            metadata={"turn": turn},
        )
        self.add_edge(cmd_node_id, obs_node_id, "produced_output", {"turn": turn})

        is_error = False
        err_snippet = ""
        if isinstance(data, dict):
            if data.get("returncode", 0) != 0 or data.get("error") or data.get("found") is False:
                is_error = True
                err_snippet = data.get("error") or data.get("stderr") or data.get("stdout") or "Command failed"
        elif "error" in user_content.lower() or "exception" in user_content.lower() or "failed" in user_content.lower():
            if not ("0 failed" in user_content.lower() or "tests passed" in user_content.lower()):
                is_error = True
                err_snippet = user_content[:500]

        if is_error:
            err_node_id = f"err:turn_{turn}"
            self.add_node(
                id=err_node_id,
                node_type="error",
                name=f"Turn {turn} Error",
                content=str(err_snippet)[:1000],
                metadata={"turn": turn},
            )
            self.add_edge(cmd_node_id, err_node_id, "produced_error", {"turn": turn})
            self.add_edge(obs_node_id, err_node_id, "contains_error", {"turn": turn})

            if self._last_error_node_id:
                self.add_edge(self._last_error_node_id, cmd_node_id, "caused_retry", {"turn": turn})
            self._last_error_node_id = err_node_id
        else:
            if self._last_error_node_id:
                self.add_edge(self._last_error_node_id, cmd_node_id, "caused_retry", {"turn": turn})
                self._last_error_node_id = None

        read_matches = re.findall(r"k\.read\(\s*['\"]([^'\"]+)['\"]", cmd_text)
        for r_path in read_matches:
            file_node_id = f"file:{r_path}"
            self.add_node(id=file_node_id, node_type="file", name=r_path, metadata={"path": r_path})
            self.add_edge(cmd_node_id, file_node_id, "read", {"turn": turn})
            self._last_read_by_file[r_path] = cmd_node_id

        search_matches = re.findall(r"k\.search\(\s*['\"]([^'\"]+)['\"]", cmd_text)
        for s_pat in search_matches:
            sym_node_id = f"pattern:{s_pat}"
            self.add_node(id=sym_node_id, node_type="symbol", name=s_pat, metadata={"pattern": s_pat})
            self.add_edge(cmd_node_id, sym_node_id, "searched", {"turn": turn})
            if isinstance(data, dict) and data.get("matches"):
                for m in data["matches"][:5]:
                    m_path = m.get("path") or m.get("file")
                    if m_path:
                        f_id = f"file:{m_path}"
                        self.add_node(id=f_id, node_type="file", name=m_path)
                        self.add_edge(cmd_node_id, f_id, "found", {"turn": turn})

        inv_matches = re.findall(r"k\.investigate\(\s*['\"]([^'\"]+)['\"]", cmd_text)
        for inv_sym in inv_matches:
            sym_node_id = f"symbol:{inv_sym}"
            self.add_node(id=sym_node_id, node_type="symbol", name=inv_sym, metadata={"symbol": inv_sym})
            self.add_edge(cmd_node_id, sym_node_id, "searched", {"turn": turn})

        patch_matches = re.findall(r"k\.patch\(\s*['\"]([^'\"]+)['\"]", cmd_text)
        for p_path in patch_matches:
            file_node_id = f"file:{p_path}"
            self.add_node(id=file_node_id, node_type="file", name=p_path, metadata={"path": p_path})
            patch_node_id = f"patch:turn_{turn}_{p_path}"
            self.add_node(
                id=patch_node_id,
                node_type="patch",
                name=f"Patch for {p_path}",
                content=cmd_text,
                metadata={"turn": turn, "file": p_path},
            )
            self.add_edge(cmd_node_id, file_node_id, "patched", {"turn": turn})
            self.add_edge(cmd_node_id, patch_node_id, "produced_patch", {"turn": turn})
            self.add_edge(patch_node_id, file_node_id, "touches_file", {"turn": turn})

            if p_path in self._last_read_by_file:
                self.add_edge(self._last_read_by_file[p_path], patch_node_id, "read_to_patch", {"turn": turn})

            self._last_patch_node_id = patch_node_id

        if "k.verify(" in cmd_text or ("k.exec(" in cmd_text and ("test" in cmd_text or "pytest" in cmd_text or "cargo" in cmd_text)):
            if self._last_patch_node_id:
                self.add_edge(self._last_patch_node_id, cmd_node_id, "tested_by", {"turn": turn})
