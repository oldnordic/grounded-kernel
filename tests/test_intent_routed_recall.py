"""Tests for Intent-Routed Recall & Graph-Walk Navigation (FR1–FR4)."""

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.kernel import connect, Kernel
from grounded_kernel.events import RecallEvent
from grounded_kernel.efficiency import compute_efficiency_receipt, format_efficiency_report, EfficiencyReceipt


class TestIntentRoutedRecall(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="test_intent_recall_")
        self.workspace = Path(self.tmpdir) / "workspace"
        self.workspace.mkdir(parents=True)
        self.ath_db = Path(self.tmpdir) / "test_atheneum.db"
        self.ath_db.touch()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_recall_tasks_route(self):
        """FR1: k.recall_tasks maps to atheneum task-list and returns task bodies."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        mock_tasks_json = json.dumps({
            "tasks": [
                {
                    "id": 101,
                    "kind": "Task",
                    "name": "Refactor scheduler",
                    "data": {
                        "title": "Refactor scheduler",
                        "status": "TODO",
                        "project_id": "grounded-kernel",
                        "description": "Clean up async queue",
                        "created_at": "2026-08-25T10:00:00Z"
                    }
                }
            ]
        })

        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_tasks_json, stderr="")
            resp = k.recall_tasks(status="TODO", project="grounded-kernel")

            self.assertTrue(resp.payload.get("available"))
            self.assertEqual(len(resp.payload.get("tasks", [])), 1)
            task = resp.payload["tasks"][0]
            self.assertEqual(task["id"], 101)
            self.assertEqual(task["status"], "TODO")
            self.assertEqual(task["description"], "Clean up async queue")

            # Check emitted event
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].verb, "recall_tasks")
            self.assertEqual(events[0].route, "tasks")
            self.assertEqual(events[0].status, "injected")
            self.assertGreater(events[0].tokens_injected, 0)

    def test_recall_wiki_route(self):
        """FR1: k.recall_wiki maps to atheneum wiki-search."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        mock_wiki_out = """_1 wiki page(s) matched_ `routing`

- **Router Architecture** (`/home/feanor/wiki/pages/router-arch.md`)
  _Inference Path Router design and details_
"""
        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_wiki_out, stderr="")
            resp = k.recall_wiki(topic="routing")

            self.assertTrue(resp.payload.get("available"))
            self.assertIn("Router Architecture", resp.payload.get("content", ""))

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].verb, "recall_wiki")
            self.assertEqual(events[0].route, "wiki")
            self.assertEqual(events[0].status, "injected")

    def test_recall_recent_route_with_since_filtering(self):
        """FR1: k.recall_recent supports discoveries/sessions/events with human since window."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        now_iso = datetime.now(timezone.utc).isoformat()
        old_iso = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()

        mock_disc_json = json.dumps({
            "count": 2,
            "discoveries": [
                {
                    "id": 201,
                    "kind": "Discovery",
                    "name": "Recent bug fix",
                    "data": {
                        "discovery_type": "Bug",
                        "target": "scheduler",
                        "timestamp": now_iso,
                    }
                },
                {
                    "id": 200,
                    "kind": "Discovery",
                    "name": "Ancient decision",
                    "data": {
                        "discovery_type": "Decision",
                        "target": "old_module",
                        "timestamp": old_iso,
                    }
                }
            ]
        })

        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_disc_json, stderr="")
            resp = k.recall_recent(kind="discoveries", since="1h")

            self.assertTrue(resp.payload.get("available"))
            items = resp.payload.get("items", [])
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], 201)

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].verb, "recall_recent")
            self.assertEqual(events[0].route, "recent")

    def test_recall_fact_route(self):
        """FR1: k.recall_fact retrieves exact key memory."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        mock_fact_json = json.dumps({
            "count": 1,
            "key": "deploy_port",
            "items": [
                {"key": "deploy_port", "content": "9876", "scope": "global"}
            ]
        })

        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_fact_json, stderr="")
            resp = k.recall_fact(key="deploy_port")

            self.assertTrue(resp.payload.get("available"))
            self.assertEqual(resp.payload.get("key"), "deploy_port")
            self.assertEqual(len(resp.payload.get("items", [])), 1)
            self.assertEqual(resp.payload["items"][0]["content"], "9876")

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].verb, "recall_fact")
            self.assertEqual(events[0].route, "fact")

    def test_navigate_graph_walk(self):
        """FR2: k.navigate performs associative BFS graph walk with typed edges."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        mock_nav_json = json.dumps({
            "query": "router",
            "entry_points": [
                {"entity_id": 301, "entity_name": "RouterConfig", "confidence": 0.95}
            ],
            "subgraphs": [
                {
                    "depth": 1,
                    "entry": {"id": 301, "kind": "Concept", "name": "RouterConfig", "data": {"body": "Core routing logic"}},
                    "entities": [
                        {"id": 301, "kind": "Concept", "name": "RouterConfig", "data": {"body": "Core routing logic"}},
                        {"id": 302, "kind": "Decision", "name": "Use Trie", "data": {"body": "Fast prefix matching"}}
                    ],
                    "edges": [
                        {"id": 1, "source": 301, "target": 302, "relation": "led_to"}
                    ]
                }
            ]
        })

        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_nav_json, stderr="")
            resp = k.navigate(query="router", depth=1, k=2)

            self.assertTrue(resp.payload.get("available"))
            self.assertEqual(len(resp.payload.get("subgraphs", [])), 1)
            sg = resp.payload["subgraphs"][0]
            self.assertEqual(len(sg.get("nodes", [])), 2)
            self.assertEqual(len(sg.get("edges", [])), 1)

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].verb, "navigate")
            self.assertEqual(events[0].route, "navigate")

    def test_navigate_honest_abstention_on_empty(self):
        """FR2: k.navigate returns honest abstain with suggested routes when no entry points match."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        events = []
        k.event_bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        mock_nav_empty = json.dumps({
            "query": "nonexistent_term",
            "entry_points": [],
            "subgraphs": []
        })

        with patch.object(k, "_run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=mock_nav_empty, stderr="")
            resp = k.navigate(query="nonexistent_term")

            self.assertFalse(resp.payload.get("available"))
            self.assertIn("routes_suggested", resp.payload)
            self.assertIn("recall_wiki", resp.payload["routes_suggested"])

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].status, "returned_nothing")

    def test_verbs_catalog_intent_descriptions(self):
        """FR4: VERBS catalog contains intent-first descriptions for all recall routes."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        verbs = getattr(k, "verbs", {})

        for vname in ["recall", "recall_tasks", "recall_wiki", "recall_recent", "recall_fact", "navigate"]:
            self.assertIn(vname, verbs)
            desc = verbs[vname] if isinstance(verbs[vname], str) else verbs[vname].get("description", "")
            self.assertTrue(len(desc) > 10, f"Verb {vname} missing substantive description: {desc}")

    def test_efficiency_receipt_per_route_telemetry(self):
        """FR3: EfficiencyReceipt tracks per-route calls, tokens, and empty returns."""
        receipt = EfficiencyReceipt(
            campaign_id="test_camp",
            total_tokens=1000,
            recall_calls_total=6,
            route_calls={"tasks": 2, "wiki": 1, "recent": 1, "fact": 1, "navigate": 1},
            route_tokens={"tasks": 200, "wiki": 150, "recent": 80, "fact": 50, "navigate": 300},
            route_empty={"wiki": 1},
        )
        data = receipt.to_dict()
        self.assertEqual(data["route_calls"]["tasks"], 2)
        self.assertEqual(data["route_tokens"]["navigate"], 300)
        self.assertEqual(data["route_empty"]["wiki"], 1)

        rep = format_efficiency_report(receipt)
        self.assertIn("Per-Route Breakdown:", rep)
        self.assertIn("tasks", rep)
        self.assertIn("navigate", rep)
        self.assertIn("wiki", rep)


if __name__ == "__main__":
    unittest.main()

