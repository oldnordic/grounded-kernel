"""Tests for Q16: Harness Self-Telemetry instrumentation."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.harness_telemetry import HarnessHealthRecord, HarnessTelemetryEmitter
from grounded_kernel.kernel import Kernel
from grounded_kernel.llm import LLMResult


class TestHarnessTelemetry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_telemetry_emission_and_jsonl_persistence(self):
        """Emitter records turns to JSONL file with all required self-health fields."""
        emitter = HarnessTelemetryEmitter(
            campaign_id="camp_test_health",
            cwd=self.root,
            server_n_ctx=32768,
            gen_budget_seconds=300.0,
            gen_budget_source="cli",
            turns_budget_source="local-override",
        )

        record = emitter.record_turn(
            phase="MUTATOR",
            turn=1,
            max_turns=25,
            extraction_method="codeblock",
            usage={"prompt_tokens": 1200, "completion_tokens": 150, "total_tokens": 1350},
            llm_latency_seconds=3.0,
            gen_wall_clock_seconds=3.5,
        )

        self.assertEqual(record.campaign_id, "camp_test_health")
        self.assertEqual(record.extraction_method, "codeblock")
        self.assertEqual(record.tokens_per_second, 50.0)  # 150 / 3.0
        self.assertEqual(record.gen_budget_source, "cli")
        self.assertEqual(record.turns_budget_source, "local-override")

        # Verify JSONL file on disk
        self.assertTrue(emitter.health_file.exists())
        lines = emitter.health_file.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        data = json.loads(lines[0])
        self.assertEqual(data["turn"], 1)
        self.assertEqual(data["prompt_tokens"], 1200)
        self.assertEqual(data["tokens_per_second"], 50.0)

    def test_context_window_warning_at_70_percent(self):
        """When prompt tokens reach >= 70% of server context window, a structured warning is emitted."""
        emitter = HarnessTelemetryEmitter(
            campaign_id="camp_ctx_warn",
            cwd=self.root,
            server_n_ctx=32768,
        )

        # 24,000 / 32,768 = 73.2% (>= 70%)
        record = emitter.record_turn(
            phase="INVESTIGATOR",
            turn=4,
            max_turns=25,
            extraction_method="codeblock",
            usage={"prompt_tokens": 24000, "completion_tokens": 200},
            llm_latency_seconds=4.0,
        )

        self.assertGreater(len(record.warnings), 0)
        self.assertIn(">= 70% threshold", record.warnings[0])
        self.assertIn("Context ceiling risk", record.warnings[0])

    def test_wall_clock_budget_warning_at_80_percent(self):
        """When generation wall clock reaches >= 80% of budget, a warning is recorded."""
        emitter = HarnessTelemetryEmitter(
            campaign_id="camp_wall_warn",
            cwd=self.root,
            server_n_ctx=32768,
            gen_budget_seconds=100.0,
            gen_budget_source="cli",
        )

        record = emitter.record_turn(
            phase="MUTATOR",
            turn=3,
            max_turns=25,
            extraction_method="codeblock",
            usage={"prompt_tokens": 1000, "completion_tokens": 50},
            llm_latency_seconds=2.0,
            gen_wall_clock_seconds=85.0,  # 85% of 100s
        )

        self.assertGreater(len(record.warnings), 0)
        self.assertIn("reached 85.0% of budget", record.warnings[0])

    def test_driver_loop_records_harness_telemetry_e2e(self):
        """Driver loop automatically logs and persists turn health records in data/harness_health/."""
        mock_k = MagicMock(spec=Kernel)
        mock_k._cwd = str(self.root)
        mock_k.event_bus = None

        mock_llm_res = LLMResult(
            "```python\nk.read('calc.py')\n```",
            None,
            {"prompt_tokens": 500, "completion_tokens": 40, "total_tokens": 540},
            latency_seconds=0.8,
            tokens_per_second=50.0,
        )

        with patch("grounded_kernel.driver.complete", return_value=mock_llm_res),              patch("grounded_kernel.driver.probe_server_context_window", return_value=32768):

            res = run_agent_loop(
                k=mock_k,
                task_statement="Fix bug in calc.py",
                max_turns=1,
                session_id="e2e_telemetry_test",
                guided=False,
            )

        health_file = self.root / "data" / "harness_health" / "e2e_telemetry_test.jsonl"
        self.assertTrue(health_file.exists(), f"Health file not found at {health_file}")
        records = [json.loads(ln) for ln in health_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["extraction_method"], "codeblock")
        self.assertEqual(records[0]["prompt_tokens"], 500)
        self.assertEqual(records[0]["completion_tokens"], 40)
        self.assertEqual(records[0]["llm_latency_seconds"], 0.8)


if __name__ == "__main__":
    unittest.main()
