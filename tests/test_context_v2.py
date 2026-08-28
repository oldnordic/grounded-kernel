"""Fail-first tests for GKH context management v2:
1. Size-triggered compaction (does not compact below budget / compacts above budget).
2. Graph-mapped cold store + k.recall (neighborhood with typed edge labels).
3. Hot cache (cached read replay does not trip duplicate rejection; invalidates on patch).
4. Supervisor-side lineage graph (render_context includes related lineage via graph walk).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from grounded_kernel import connect
from grounded_kernel.driver import ContextPager, run_agent_loop
from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView
from grounded_kernel.cold_store import ColdStore

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")
needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists(), f"unified magellan DB missing at {MAGELLAN_DB}"
)


class TestContextManagementV2(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.cwd = self.td.name
        self.k = connect("magellan", cwd=self.cwd)

    def tearDown(self):
        self.td.cleanup()

    def test_size_triggered_compaction_below_and_above_budget(self):
        """Compaction must NOT trigger when prompt fits budget; must trigger above budget."""
        # 1. Below budget: 10 turns with small content (< 48k tokens / < 2000 chars)
        pager = ContextPager(self.k, max_prompt_tokens=48000)
        messages = [
            {"role": "system", "content": "System instructions"},
            {"role": "user", "content": "Initial task statement"},
        ]
        for t in range(1, 6):
            messages.append({"role": "assistant", "content": f"```python\nk.read('file_{t}.py')\n```"})
            messages.append({"role": "user", "content": json.dumps({"path": f"file_{t}.py", "found": True, "content": f"data {t}"})})
        messages.append({"role": "assistant", "content": "Planning next step"})
        messages.append({"role": "user", "content": "Proceed"})

        paged_below = pager.page_messages(messages, current_turn=6)
        # Verify NO compaction card was inserted below budget
        card_found = any("[COMPACTED" in str(m.get("content", "")) for m in paged_below)
        self.assertFalse(card_found, "Compaction should not trigger while prompt fits attention budget")
        # Full fidelity messages count preserved
        self.assertEqual(len(paged_below), len(messages))

        # 2. Above budget: small budget (e.g. 200 tokens) with large messages
        tight_pager = ContextPager(self.k, max_prompt_tokens=200)
        heavy_messages = [
            {"role": "system", "content": "System instructions"},
            {"role": "user", "content": "Initial task statement"},
        ]
        for t in range(1, 6):
            heavy_messages.append({"role": "assistant", "content": f"```python\nk.exec('cmd_{t}')\n```"})
            heavy_messages.append({"role": "user", "content": json.dumps({
                "command": f"cmd_{t}",
                "stdout": ("HEAVY_OUTPUT_DATA_" * 50) + f"_{t}",
                "returncode": 0,
            })})
        heavy_messages.append({"role": "assistant", "content": "Recent thinking"})
        heavy_messages.append({"role": "user", "content": "Recent observation"})

        paged_above = tight_pager.page_messages(heavy_messages, current_turn=6)
        card_above_found = any("[COMPACTED PREVIOUS TURNS CONTEXT GRAPH]" in str(m.get("content", "")) for m in paged_above)
        self.assertTrue(card_above_found, "Compaction MUST trigger when prompt exceeds attention budget")
        self.assertLess(len(paged_above), len(heavy_messages))

    def test_graph_cold_store_and_recall_neighborhood(self):
        """k.recall must return node and 1-hop neighborhood with typed edge relations."""
        self.k.cold_store.record_turn(
            assistant_content="```python\nk.search('matexpr.py')\n```",
            user_content=json.dumps({"pattern": "matexpr.py", "matches": [{"path": "sympy/matrices/expressions/matexpr.py"}]}),
            turn=1,
        )
        self.k.cold_store.record_turn(
            assistant_content="```python\nk.read('sympy/matrices/expressions/matexpr.py', 10, 20)\n```",
            user_content=json.dumps({"path": "sympy/matrices/expressions/matexpr.py", "found": True, "content": "def _eval_is_zero(): pass"}),
            turn=2,
        )
        self.k.cold_store.record_turn(
            assistant_content="```python\nk.patch('sympy/matrices/expressions/matexpr.py', 'pass', 'return False')\n```",
            user_content=json.dumps({"path": "sympy/matrices/expressions/matexpr.py", "applied": True}),
            turn=3,
        )
        self.k.cold_store.record_turn(
            assistant_content="```python\nk.exec('pytest sympy/matrices/tests/test_matexpr.py')\n```",
            user_content=json.dumps({"command": "pytest", "returncode": 1, "stderr": "AssertionError: shape mismatch on turn 4"}),
            turn=4,
        )
        self.k.cold_store.record_turn(
            assistant_content="```python\nk.patch('sympy/matrices/expressions/matexpr.py', 'return False', 'return self._is_zero')\n```",
            user_content=json.dumps({"path": "sympy/matrices/expressions/matexpr.py", "applied": True}),
            turn=5,
        )

        # 1. Query patches touching file
        resp = self.k.recall("patches touching matexpr.py")
        self.assertTrue(resp["available"])
        self.assertTrue(resp.payload.get("cold_store"))
        hit = resp.payload["cold_store"][0]
        self.assertEqual(hit["node"]["node_type"], "patch")
        # Verify 1-hop neighborhood has typed relations
        rel_types = [e["relation"] for e in hit["out_edges"]] + [e["relation"] for e in hit["in_edges"]]
        self.assertTrue(any(r in ("patched", "touches_file", "produced_patch", "tested_by", "read_to_patch") for r in rel_types))

        # 2. Query errors from turn 4
        err_resp = self.k.recall("errors from turn 4")
        self.assertTrue(err_resp.payload.get("cold_store"))
        err_hit = err_resp.payload["cold_store"][0]
        self.assertEqual(err_hit["node"]["node_type"], "error")
        err_rels = [e["relation"] for e in err_hit["out_edges"]] + [e["relation"] for e in err_hit["in_edges"]]
        self.assertTrue("caused_retry" in err_rels or "produced_error" in err_rels or "contains_error" in err_rels)

    def test_hot_cache_hit_free_replay_and_invalidation_on_patch(self):
        """k.read is cached in hot cache; replay doesn't count as duplicate; invalidates on patch."""
        test_file = Path(self.cwd) / "mod.py"
        test_file.write_text("line 1\nline 2\nline 3\nline 4\nline 5\n", encoding="utf-8")

        # 1. First read: cache miss, cached into hot_cache
        r1 = self.k.read("mod.py", start=1, end=3)
        self.assertFalse(r1.payload.get("cached", False))
        self.assertTrue(self.k.has_hot_cache("mod.py", 1, 3))

        # 2. Second read: cache hit
        r2 = self.k.read("mod.py", start=1, end=3)
        self.assertTrue(r2.payload.get("cached", False))

        # 3. Duplicate check in driver: code re-reading cached span is treated as free replay
        read_code = "print(k.read('mod.py', 1, 3))"
        self.assertTrue(self.k.is_hot_cache_hit(read_code))

        # 4. Patch invalidates cache
        self.k.patch("mod.py", "line 2", "line 2 modified")
        self.assertFalse(self.k.has_hot_cache("mod.py", 1, 3))

        # 5. Third read: fresh read after invalidation
        r3 = self.k.read("mod.py", start=1, end=3)
        self.assertFalse(r3.payload.get("cached", False))
        self.assertIn("line 2 modified", r3.payload.get("content", ""))

    def test_driver_hot_cache_replay_not_rejected_as_duplicate(self):
        """End-to-end through run_agent_loop: the model emits the identical k.read
        code block twice; the replay must execute (hot cache) instead of tripping
        the duplicate-code rejection."""
        target = Path(self.cwd) / "replay_target.txt"
        target.write_text("alpha\nbeta\ngamma\ndelta\n", encoding="utf-8")

        class ReplayHandler(BaseHTTPRequestHandler):
            request_count = 0

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                req = json.loads(body)
                msgs = req.get("messages", [])
                last = msgs[-1]["content"] if msgs else ""
                ReplayHandler.request_count += 1
                if "alpha" in last and "cached" not in last:
                    # First observation came back: emit the SAME code block again.
                    resp_content = "```python\nprint(k.read('replay_target.txt', 1, 3))\n```"
                elif "cached" in last:
                    resp_content = "Cache replay confirmed.\nDONE"
                else:
                    resp_content = "```python\nprint(k.read('replay_target.txt', 1, 3))\n```"
                payload = json.dumps({"choices": [{"message": {"content": resp_content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), ReplayHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{server.server_address[1]}"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            res = run_agent_loop(self.k, "read the target file twice", max_turns=4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for var in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"):
                os.environ.pop(var, None)

        self.assertEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        rejection = [m for m in user_msgs if "already executed this exact code block" in m]
        self.assertFalse(rejection, f"hot-cache replay was rejected as duplicate: {rejection}")
        # Both executions produced observations containing the file content.
        obs_with_content = [m for m in user_msgs if "alpha" in m]
        self.assertGreaterEqual(len(obs_with_content), 2)

    def test_supervisor_lineage_graph_walk_includes_related_lineage(self):
        """LearningLogView graph walk from current_parent_id must include related lineage with shared targets."""
        db_path = Path(self.cwd) / "evo_graph.db"
        evo_log = EvolutionaryLog(db_path)

        # Task A: Prior task that touched matexpr.py and failed with a specific anti-pattern
        org_a1 = EpisodeOrganism(
            id="org-a1",
            task_id="task-sympy-prev",
            iteration=1,
            target_files=["sympy/matrices/expressions/matexpr.py"],
            reproduction_code="import sympy; sympy.MatrixSymbol('X', 2, 2)",
            reproduction_passed=True,
            fitness=0.4,
            status="failed",
            reflection="Modifying shape tuple directly breaks immutable MatrixExpr.",
        )
        evo_log.add_organism(org_a1)

        # Task B: Current task on a different issue, but targeting matexpr.py
        org_b1 = EpisodeOrganism(
            id="org-b1",
            task_id="task-sympy-curr",
            iteration=1,
            target_files=["sympy/matrices/expressions/matexpr.py"],
            fitness=0.5,
            status="failed",
            reflection="Tried modifying args directly.",
        )
        evo_log.add_organism(org_b1)

        view = LearningLogView(evo_log)
        rendered = view.render_context("task-sympy-curr", current_parent_id="org-b1")

        # Must include the related anti-pattern and target file from Task A reachable via graph walk
        self.assertIn("sympy/matrices/expressions/matexpr.py", rendered)
        self.assertIn("Modifying shape tuple directly breaks immutable MatrixExpr", rendered)

    def test_render_context_sanitizes_legacy_json_reflection_and_shows_age(self):
        """A reflection written by the pre-mutator-fix mutator (commit before
        b7d176a39) is raw {"reflection": ..., "improved_recipe": [...]} JSON, not
        prose. render_context must not embed that JSON verbatim — a model shown
        it imitates the JSON *shape* as if it were guidance (the
        fixtures/generate_receipts.py contamination, 2026-08-28 phase2d retest).
        It must also surface a relative-time marker computed from created_at."""
        db_path = Path(self.cwd) / "evo_graph_contaminated.db"
        evo_log = EvolutionaryLog(db_path)

        three_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        contaminated = json.dumps({"reflection": "the actual note", "improved_recipe": ["step1", "step2"]})
        org_a1 = EpisodeOrganism(
            id="org-a1",
            task_id="task-legacy-prev",
            iteration=1,
            target_files=["sympy/matrices/expressions/matexpr.py"],
            fitness=0.4,
            status="failed",
            reflection=contaminated,
            created_at=three_hours_ago,
        )
        evo_log.add_organism(org_a1)

        org_b1 = EpisodeOrganism(
            id="org-b1",
            task_id="task-legacy-curr",
            iteration=1,
            target_files=["sympy/matrices/expressions/matexpr.py"],
            fitness=0.5,
            status="failed",
            reflection="Tried modifying args directly.",
        )
        evo_log.add_organism(org_b1)

        view = LearningLogView(evo_log)
        rendered = view.render_context("task-legacy-curr", current_parent_id="org-b1")

        self.assertNotIn("improved_recipe", rendered, f"raw contaminated JSON leaked into rendered context:\n{rendered}")
        self.assertNotIn(contaminated, rendered)
        self.assertIn("legacy record", rendered, f"expected a sanitization marker in:\n{rendered}")
        self.assertIn("3h ago", rendered, f"expected a relative-time marker in:\n{rendered}")


if __name__ == "__main__":
    unittest.main()
