"""Tests for Trace Labeler (docs/trace_labeler_spec.md).

Pre-registered bars:
1. Fail-first: tests written before implementation fail; pass after.
2. Unit tests: outcome-gate eligibility, verb-chain extraction, certified-calc shortcut, confusion-probe.
3. Integration test on data/router_dataset/traces_real.jsonl: conservation law holds.
4. Report honesty: counts in label_report.json match output lines exactly.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.trace_labeler import TraceLabeler, extract_verb_chain, is_math_prompt


class TestTraceLabelerUnits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vocab = ["read", "write", "patch", "calc", "solve", "status", "exec", "investigate"]

    def test_extract_verb_chain_from_python_code(self):
        response = """```python
k.read("src/mod.py")
k.investigate("foo")
k.patch("src/mod.py", "a", "b")
```"""
        verbs = extract_verb_chain(response, self.vocab)
        self.assertEqual(verbs, ["read", "investigate", "patch"])

    def test_extract_verb_chain_ignores_unknown_verbs(self):
        response = "k.non_existent_verb('foo')\nk.read('bar')"
        verbs = extract_verb_chain(response, self.vocab)
        self.assertEqual(verbs, ["read"])

    def test_is_math_prompt(self):
        self.assertTrue(is_math_prompt("compute 15% tip on 84.50 exactly"))
        self.assertTrue(is_math_prompt("what is 217 * 84?"))
        self.assertTrue(is_math_prompt("calculate 123 + 456"))
        self.assertFalse(is_math_prompt("implement the user authentication service"))

    def test_outcome_gate_eligibility(self):
        # 1 verified by status=resolved, 1 verified by keep, 1 verified by certified, 1 unverified
        traces = [
            {"id": 1, "prompt": "p1", "response": "k.read('a')", "status": "resolved", "certified": False},
            {"id": 2, "prompt": "p2", "response": "k.write('a', 'b')", "ledger_status": "keep", "certified": False},
            {"id": 3, "prompt": "p3", "response": "k.calc('1+1')", "certified": True},
            {"id": 4, "prompt": "p4", "response": "k.read('a')", "status": "unresolved", "certified": False},
            {"id": 5, "prompt": "p5", "response": "no tool calls here", "certified": True},
        ]
        traces_file = Path(self.tmp.name) / "traces.jsonl"
        with open(traces_file, "w", encoding="utf-8") as f:
            for t in traces:
                f.write(json.dumps(t) + "\n")

        out_labeled = Path(self.tmp.name) / "labeled.jsonl"
        out_report = Path(self.tmp.name) / "report.json"

        labeler = TraceLabeler(vocab=self.vocab)
        report = labeler.process_traces(
            traces_path=traces_file,
            out_labeled_path=out_labeled,
            out_report_path=out_report,
        )

        self.assertEqual(report["input_traces"], 5)
        self.assertEqual(report["labeled"], 3)
        self.assertEqual(report["excluded_unverified"], 1)
        self.assertEqual(report["excluded_no_verbs"], 1)
        self.assertEqual(
            report["labeled"] + report["excluded_unverified"] + report["excluded_no_verbs"],
            report["input_traces"],
        )

    def test_confusion_probe_detection(self):
        traces = [
            {"id": 1, "prompt": "compute 15% tip on 84.50 exactly", "response": "k.status()", "status": "resolved"},
        ]
        traces_file = Path(self.tmp.name) / "traces.jsonl"
        with open(traces_file, "w", encoding="utf-8") as f:
            for t in traces:
                f.write(json.dumps(t) + "\n")

        out_labeled = Path(self.tmp.name) / "labeled.jsonl"
        out_report = Path(self.tmp.name) / "report.json"

        labeler = TraceLabeler(vocab=self.vocab)
        report = labeler.process_traces(
            traces_path=traces_file,
            out_labeled_path=out_labeled,
            out_report_path=out_report,
        )

        self.assertEqual(len(report["confusion_probe"]), 1)
        self.assertEqual(report["confusion_probe"][0]["verb"], "status")


class TestTraceLabelerIntegration(unittest.TestCase):
    def test_real_dataset_labeling_conservation(self):
        real_traces = Path(__file__).resolve().parent.parent / "data" / "router_dataset" / "traces_real.jsonl"
        vocab_path = Path(__file__).resolve().parent.parent / "data" / "router_dataset" / "vocab_verbs.json"
        if not real_traces.exists() or not vocab_path.exists():
            self.skipTest("Real router dataset traces or vocab missing")

        with open(vocab_path, "r", encoding="utf-8") as f:
            vocab_data = json.load(f)
        vocab = vocab_data.get("verbs", [])

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        out_labeled = Path(tmp.name) / "labeled_real.jsonl"
        out_report = Path(tmp.name) / "label_report.json"

        labeler = TraceLabeler(vocab=vocab)
        report = labeler.process_traces(
            traces_path=real_traces,
            out_labeled_path=out_labeled,
            out_report_path=out_report,
        )

        # Count actual lines in labeled_real.jsonl
        labeled_lines = out_labeled.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(labeled_lines), report["labeled"])

        # Conservation bar: input == labeled + excluded_unverified + excluded_no_verbs
        self.assertEqual(
            report["input_traces"],
            report["labeled"] + report["excluded_unverified"] + report["excluded_no_verbs"],
        )
        self.assertGreater(report["labeled"], 0)


if __name__ == "__main__":
    unittest.main()
