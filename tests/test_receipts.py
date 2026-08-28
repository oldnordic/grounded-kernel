"""Tests for the receipts layer (receipts.py) — the only module allowed to
run raw subprocess. Covers the input_text/stdin provenance extension."""

import unittest

from grounded_kernel.receipts import run_command


class TestRunCommandStdin(unittest.TestCase):
    def test_input_text_round_trips_through_cat(self):
        receipt = run_command(["cat"], cwd="/tmp", timeout=10, input_text="hello receipts\n")
        self.assertEqual(receipt.returncode, 0)
        self.assertEqual(receipt.stdout, "hello receipts\n")
        self.assertFalse(receipt.timed_out)

    def test_input_text_is_recorded_on_the_receipt(self):
        receipt = run_command(["cat"], cwd="/tmp", timeout=10, input_text="abc123")
        self.assertEqual(receipt.stdin, "abc123")

    def test_no_input_text_defaults_to_empty_stdin(self):
        receipt = run_command(["echo", "hi"], cwd="/tmp", timeout=10)
        self.assertEqual(receipt.returncode, 0)
        self.assertEqual(receipt.stdin, "")

    def test_to_dict_includes_stdin(self):
        receipt = run_command(["cat"], cwd="/tmp", timeout=10, input_text="abc")
        d = receipt.to_dict()
        self.assertEqual(d["stdin"], "abc")
        self.assertEqual(d["stdout"], "abc")

    def test_timed_out_receipt_still_records_stdin(self):
        receipt = run_command(
            ["python3", "-c", "import sys,time; sys.stdin.readline(); time.sleep(30)"],
            cwd="/tmp",
            timeout=1,
            input_text="partial input\n",
        )
        self.assertTrue(receipt.timed_out)
        self.assertEqual(receipt.stdin, "partial input\n")


if __name__ == "__main__":
    unittest.main()
