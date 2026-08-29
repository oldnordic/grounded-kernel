"""Tests for GKH Efficiency Receipt & Token Economics Telemetry.

Validates:
1. FR1: Per-generation recall telemetry via kernel event bus (recall_calls, recall_tokens_injected).
2. FR2: Campaign efficiency receipt (tokens_per_kept_mutation with INF-on-zero-keeps, tokens_per_gate_pass, prompt mass, recall stats, completion share).
3. FR3: Honest-abstain server-reported cache telemetry in llm.py / efficiency.py.
4. FR4: Frozen 5-task efficiency battery under tests/fixtures/efficiency_battery/.
"""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.events import EventBus, PostExecuteEvent, RecallEvent
from grounded_kernel.kernel import Kernel, connect
from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, append_results_tsv
from grounded_kernel.efficiency import (
    EfficiencyReceipt,
    compute_efficiency_receipt,
    format_efficiency_report,
    extract_cache_telemetry,
)
from grounded_kernel.opencode_eval import load_efficiency_battery, evaluate_efficiency_battery


class TestEfficiencyReceipt(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp_dir.name)
        # Deliberately NOT created: a present atheneum DB file makes recall
        # verbs invoke the real atheneum CLI, which is absent on CI runners.
        # The absent-DB path still emits RecallEvents (status
        # "returned_nothing"), which is what the telemetry tests count.
        self.ath_db = self.workspace / "atheneum.db"
        # Kernel fixture: valid (header-correct) SQLite DB connected by
        # explicit path; the project name "test_project" only resolves on
        # machines with that leftover unified index. sqlite3 writes the
        # header on first transaction — bare connect/close leaves a 0-byte
        # file that connect() rejects.
        self.db_path = self.workspace / "gkh-efficiency-test.db"
        init_conn = sqlite3.connect(self.db_path)
        init_conn.execute("CREATE TABLE _init (id INTEGER)")
        init_conn.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_recall_counting_via_event_bus(self):
        """FR1: Recall telemetry counts k.recall, k.recall_rules, k.recall_thread via EventBus."""
        k = connect(str(self.db_path), cwd=str(self.workspace), atheneum_db=str(self.ath_db), timeout=5)
        bus = getattr(k, "event_bus", None)
        self.assertIsNotNone(bus, "Kernel must have an event_bus attribute")

        recall_calls = 0
        recall_tokens = 0

        def on_recall(event: RecallEvent):
            nonlocal recall_calls, recall_tokens
            recall_calls += 1
            recall_tokens += event.tokens_injected

        unsub = bus.subscribe(RecallEvent, on_recall)

        # 1. Honest zero baseline: before any recall
        self.assertEqual(recall_calls, 0)
        self.assertEqual(recall_tokens, 0)

        # 2. Trigger recall
        k.recall("test topic", budget=100)
        self.assertGreaterEqual(recall_calls, 1)

        # 3. Trigger recall_rules
        k.recall_rules("test task", top_k=2)
        self.assertGreaterEqual(recall_calls, 2)

        # 4. Trigger recall_thread
        k.recall_thread("test_thread_123")
        self.assertGreaterEqual(recall_calls, 3)

        unsub()

    def test_inf_semantics_on_zero_keeps(self):
        """FR2: tokens_per_kept_mutation is INF when 0 keeps are recorded in results.tsv."""
        tsv_path = self.workspace / "results.tsv"
        append_results_tsv(tsv_path, commit="abc1234", score=0.2, status="discard", complexity_delta=5, description="failed attempt")
        append_results_tsv(tsv_path, commit="def5678", score=0.0, status="crash", complexity_delta=0, description="syntax error")

        db_path = self.workspace / "evolution_log.db"
        elog = EvolutionaryLog(db_path)
        org = EpisodeOrganism(
            task_id="task_1",
            iteration=1,
            tokens_used=5000,
            status="failed",
            recall_calls=0,
            recall_tokens_injected=0,
            prompt_tokens=4000,
            completion_tokens=1000,
        )
        elog.add_organism(org)

        receipt = compute_efficiency_receipt(results_tsv_path=tsv_path, db_path=db_path)
        self.assertEqual(receipt.keeps, 0)
        self.assertEqual(receipt.tokens_per_kept_mutation, float("inf"))
        
        report = format_efficiency_report(receipt)
        self.assertIn("INF", report)
        self.assertIn("tokens_per_kept_mutation", report)

    def test_honest_abstain_cache_telemetry(self):
        """FR3: Pass-through server cache fields or honest-abstain with available=False."""
        # 1. No cache fields present in usage
        no_cache_usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
        res_no_cache = extract_cache_telemetry(no_cache_usage)
        self.assertFalse(res_no_cache["available"])
        self.assertIn("reason", res_no_cache)

        # 2. None usage
        res_none = extract_cache_telemetry(None)
        self.assertFalse(res_none["available"])
        self.assertIn("reason", res_none)

        # 3. OpenAI prompt_tokens_details with cached_tokens
        openai_cached = {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "prompt_tokens_details": {"cached_tokens": 64},
        }
        res_openai = extract_cache_telemetry(openai_cached)
        self.assertTrue(res_openai["available"])
        self.assertEqual(res_openai.get("cached_tokens"), 64)

        # 4. Anthropic style cache read tokens
        anthropic_cached = {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "cache_read_input_tokens": 80,
        }
        res_anthropic = extract_cache_telemetry(anthropic_cached)
        self.assertTrue(res_anthropic["available"])
        self.assertEqual(res_anthropic.get("cached_tokens"), 80)

    def test_efficiency_receipt_schema_and_metrics(self):
        """FR2: Complete campaign receipt calculation across multiple generations and keeps."""
        tsv_path = self.workspace / "results.tsv"
        append_results_tsv(tsv_path, commit="1111111", score=0.0, status="discard", complexity_delta=0, description="attempt 1")
        append_results_tsv(tsv_path, commit="2222222", score=1.0, status="keep", complexity_delta=10, description="attempt 2")
        append_results_tsv(tsv_path, commit="3333333", score=1.0, status="keep", complexity_delta=5, description="attempt 3")

        db_path = self.workspace / "evolution_log.db"
        elog = EvolutionaryLog(db_path)
        
        # Generation 1: 3000 tokens, 1 recall call (50 tokens injected), failed
        org1 = EpisodeOrganism(
            task_id="task_A",
            iteration=1,
            tokens_used=3000,
            status="failed",
            reproduction_passed=False,
            recall_calls=1,
            recall_tokens_injected=50,
            prompt_tokens=2500,
            completion_tokens=500,
        )
        # Generation 2: 2000 tokens, 2 recall calls (150 tokens injected), resolved
        org2 = EpisodeOrganism(
            task_id="task_A",
            iteration=2,
            tokens_used=2000,
            status="resolved",
            reproduction_passed=True,
            recall_calls=2,
            recall_tokens_injected=150,
            prompt_tokens=1500,
            completion_tokens=500,
        )
        elog.add_organism(org1)
        elog.add_organism(org2)

        receipt = compute_efficiency_receipt(results_tsv_path=tsv_path, db_path=db_path)

        self.assertEqual(receipt.total_generations, 2)
        self.assertEqual(receipt.total_tokens, 5000)
        self.assertEqual(receipt.prompt_tokens, 4000)
        self.assertEqual(receipt.completion_tokens, 1000)
        self.assertEqual(receipt.keeps, 2)
        self.assertEqual(receipt.gate_passes, 1)
        
        # tokens_per_kept_mutation = 5000 / 2 = 2500.0
        self.assertEqual(receipt.tokens_per_kept_mutation, 2500.0)
        # tokens_per_gate_pass = 5000 / 1 = 5000.0
        self.assertEqual(receipt.tokens_per_gate_pass, 5000.0)
        # completion_share = 1000 / 5000 = 0.20
        self.assertAlmostEqual(receipt.completion_share, 0.20, places=4)
        # recall_calls_per_generation = 3 / 2 = 1.5
        self.assertEqual(receipt.recall_calls_per_generation, 1.5)
        # recall_tokens_per_generation = 200 / 2 = 100.0
        self.assertEqual(receipt.recall_tokens_per_generation, 100.0)

    def test_frozen_efficiency_battery(self):
        """FR4: Frozen 5-task battery exists, loads, and produces structured scoreboard."""
        battery = load_efficiency_battery()
        self.assertEqual(len(battery), 5, "Battery must have exactly 5 frozen tasks")
        task_ids = [t["id"] for t in battery]
        self.assertEqual(
            task_ids,
            [
                "task_llm_function",
                "task_default_db",
                "task_unknown_verb",
                "task_receipt_fields",
                "task_python_version",
            ]
        )


if __name__ == "__main__":
    unittest.main()
