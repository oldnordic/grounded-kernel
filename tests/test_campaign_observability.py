"""Tests for GKH Campaign Observability Pack (FR1 - FR4).

Validates:
1. FR1: Per-generation transcript persistence to transcripts/<campaign_id>/gen_NNN.jsonl with compaction markers.
2. FR2: Recall visibility split (driver auto-recall vs model recall, fired/returned_nothing/injected states).
3. FR3: Campaign-scoped efficiency receipt (default latest, --all aggregate, and --live readout).
4. FR4: Post-compaction recall mandate injection (env toggleable) and GCOT post-compaction amnesia detector.
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.detectors import detect_post_compaction_amnesia
from grounded_kernel.driver import ContextPager, persist_generation_transcript
from grounded_kernel.efficiency import (
    EfficiencyReceipt,
    compute_efficiency_receipt,
    format_efficiency_report,
)
from grounded_kernel.events import EventBus, RecallEvent
from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, append_results_tsv
from grounded_kernel.kernel import Kernel, connect


class TestCampaignObservability(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp_dir.name)
        # Deliberately NOT created: a present atheneum DB file makes recall
        # verbs invoke the real atheneum CLI, which is absent on CI runners.
        # The absent-DB path still emits RecallEvents with origin/status,
        # which is what the observability tests assert on.
        self.ath_db = self.workspace / "atheneum.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_transcript_persistence_with_compaction_markers(self):
        """FR1: Transcripts written to transcripts/<campaign_id>/gen_NNN.jsonl including compaction events."""
        campaign_id = "test_camp_001"
        messages = [
            {"role": "system", "content": "You are GKH agent."},
            {"role": "user", "content": "Fix the issue in math.py."},
            {"role": "assistant", "content": "```python\nk.read('math.py')\n```"},
            {"role": "user", "content": '{"path": "math.py", "content": "def add(a, b): return a + b"}'},
        ]
        compaction_events = [
            {"type": "compaction", "turns_moved": 2, "cold_store_refs": ["turn_1", "turn_2"]}
        ]

        out_path = persist_generation_transcript(
            workspace_root=self.workspace,
            campaign_id=campaign_id,
            generation=1,
            messages=messages,
            compaction_events=compaction_events,
        )

        self.assertTrue(out_path.exists(), f"Transcript file {out_path} must exist")
        self.assertEqual(out_path.name, "gen_001.jsonl")
        self.assertEqual(out_path.parent.name, campaign_id)

        lines = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        # 4 messages + 1 compaction marker = 5 entries
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[0]["role"], "system")
        self.assertIn("estimated_tokens", lines[0])
        self.assertEqual(lines[-1]["type"], "compaction")
        self.assertEqual(lines[-1]["turns_moved"], 2)

    def test_recall_origin_split_and_status_tracking(self):
        """FR2: RecallEvent tags origin (driver vs model) and status (fired/returned_nothing/injected)."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        bus = getattr(k, "event_bus", None)
        self.assertIsNotNone(bus)

        events: list[RecallEvent] = []
        bus.subscribe(RecallEvent, lambda ev: events.append(ev))

        # 1. Driver turn-start recall (origin="driver") - with empty atheneum -> returned_nothing
        k.recall("unknown_topic_12345", budget=100, origin="driver")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].origin, "driver")
        self.assertEqual(events[0].status, "returned_nothing")

        # 2. Driver rule recall (origin="driver")
        k.recall_rules("math problem", top_k=2, origin="driver")
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1].origin, "driver")

        # 3. Model-initiated recall (origin="model")
        k.recall("math problem", budget=100, origin="model")
        self.assertEqual(len(events), 3)
        self.assertEqual(events[2].origin, "model")

    def test_campaign_scoped_efficiency_receipt(self):
        """FR3: Efficiency receipt scopes by campaign_id (default latest, --all aggregate, --live)."""
        db_path = self.workspace / "evolution_log.db"
        elog = EvolutionaryLog(db_path)

        # Campaign 1: camp_old (10,000 tokens, 1 keep)
        org1 = EpisodeOrganism(
            task_id="camp_old",
            iteration=1,
            tokens_used=10000,
            status="resolved",
            reproduction_passed=True,
            driver_recall_calls=4,
            model_recall_calls=1,
            recall_empty_calls=2,
            recall_tokens_injected=200,
        )
        elog.add_organism(org1)

        # Campaign 2: camp_new (2,000 tokens, 0 keeps)
        org2 = EpisodeOrganism(
            task_id="camp_new",
            iteration=1,
            tokens_used=2000,
            status="failed",
            reproduction_passed=False,
            driver_recall_calls=2,
            model_recall_calls=0,
            recall_empty_calls=1,
            recall_tokens_injected=50,
        )
        elog.add_organism(org2)

        # Default query should pick the latest campaign (camp_new)
        receipt_latest = compute_efficiency_receipt(db_path=db_path)
        self.assertEqual(receipt_latest.campaign_id, "camp_new")
        self.assertEqual(receipt_latest.total_tokens, 2000)
        self.assertEqual(receipt_latest.total_generations, 1)
        self.assertEqual(receipt_latest.tokens_per_kept_mutation, float("inf"))

        # Explicit campaign scoping (camp_old)
        receipt_old = compute_efficiency_receipt(db_path=db_path, campaign_id="camp_old")
        self.assertEqual(receipt_old.campaign_id, "camp_old")
        self.assertEqual(receipt_old.total_tokens, 10000)
        self.assertEqual(receipt_old.total_generations, 1)

        # All campaigns aggregate (--all)
        receipt_all = compute_efficiency_receipt(db_path=db_path, all_campaigns=True)
        self.assertEqual(receipt_all.total_tokens, 12000)
        self.assertEqual(receipt_all.total_generations, 2)

        # Live report formatting
        live_report = format_efficiency_report(receipt_latest, live=True)
        self.assertIn("LIVE IN-FLIGHT", live_report)
        self.assertIn("camp_new", live_report)

    def test_post_compaction_recall_mandate_injection(self):
        """FR4: Mandate directive injected into history card ONLY when compaction actually fires."""
        k = connect("grounded-kernel", cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        pager = ContextPager(k, max_prompt_tokens=100)  # Very low token budget to force compaction

        # Build 10 turns of messages
        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Initial task"},
        ]
        for i in range(1, 6):
            messages.append({"role": "assistant", "content": f"```python\nk.read('file_{i}.py')\n```"})
            messages.append({"role": "user", "content": json.dumps({"path": f"file_{i}.py", "content": "x = 1\n" * 100})})

        # 1. Compaction with GKH_COMPACTION_MANDATE=1 (default)
        os.environ["GKH_COMPACTION_MANDATE"] = "1"
        paged_mandate = pager.page_messages(messages, current_turn=6)
        card_content = "\n".join(m["content"] for m in paged_mandate if "COMPACTED" in m["content"])
        self.assertIn("CONTEXT COMPACTED", card_content)
        self.assertIn("k.recall", card_content)

        # 2. Compaction with GKH_COMPACTION_MANDATE=0 (A/B toggle)
        os.environ["GKH_COMPACTION_MANDATE"] = "0"
        paged_no_mandate = pager.page_messages(messages, current_turn=6)
        card_content_no = "\n".join(m["content"] for m in paged_no_mandate if "COMPACTED" in m["content"])
        self.assertNotIn("CONTEXT COMPACTED: Earlier turns were moved to cold store", card_content_no)

        # 3. Under-budget messages (no compaction)
        small_messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Short task"},
            {"role": "assistant", "content": "Done"},
        ]
        paged_small = pager.page_messages(small_messages, current_turn=1)
        card_small = "\n".join(m["content"] for m in paged_small)
        self.assertNotIn("CONTEXT COMPACTED", card_small)

    def test_detect_post_compaction_amnesia(self):
        """FR4: GCOT amnesia detector catches duplicate-read after compaction and uncertainty without recall."""
        # 1. Duplicate read after compaction
        dup_text = "Let me check the source code:\n```python\nk.read('src/math_lib.py', start=1, end=50)\n```"
        res_dup = detect_post_compaction_amnesia(
            dup_text,
            read_paths_prior={"src/math_lib.py"},
            has_compaction=True,
        )
        self.assertIsNotNone(res_dup)
        self.assertEqual(res_dup.get("rule_id"), "post-compaction-amnesia")

        # 2. Uncertainty language without recall
        uncertain_text = "I don't have access to earlier work or what was previously tried, so let me write a new test."
        res_uncertain = detect_post_compaction_amnesia(uncertain_text, has_compaction=True)
        self.assertIsNotNone(res_uncertain)
        self.assertEqual(res_uncertain.get("rule_id"), "post-compaction-amnesia")

        # 3. Uncertainty language WITH self-healing recall in same turn -> does not fire
        healing_text = "I cannot see earlier turns, so I will query the memory:\n```python\nk.recall('test_bug')\n```"
        res_healing = detect_post_compaction_amnesia(healing_text, has_compaction=True)
        self.assertIsNone(res_healing)

        # 4. Clean turn without amnesia -> None
        clean_text = "```python\nk.patch('src/math_lib.py', target='a - b', replacement='a + b')\n```"
        res_clean = detect_post_compaction_amnesia(clean_text, read_paths_prior={"other_file.py"}, has_compaction=True)
        self.assertIsNone(res_clean)


if __name__ == "__main__":
    unittest.main()
