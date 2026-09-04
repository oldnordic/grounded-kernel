import unittest

from grounded_kernel.context_graph import MechanicalTaskLedger, TaskLedgerStepStatus
from grounded_kernel.receipts import CommandReceipt


def receipt(argv, returncode=0):
    return CommandReceipt(
        argv=tuple(argv),
        cwd="/tmp",
        returncode=returncode,
        stdout="",
        stderr="",
        started_at="2026-09-04T00:00:00Z",
        duration_ms=1,
    )


class TestMechanicalLedgerStrict(unittest.TestCase):
    def test_unrelated_inspection_does_not_complete_target_inspection(self):
        ledger = MechanicalTaskLedger(target_files=["src/foo.py"], verify_cmd="pytest tests/test_foo.py")

        ledger.process_receipt(receipt(["grep", "-R", "foo", "other.py"]))

        self.assertEqual(ledger.steps[0].status, TaskLedgerStepStatus.PENDING)

    def test_unrelated_write_does_not_complete_target_patch(self):
        ledger = MechanicalTaskLedger(target_files=["src/foo.py"], verify_cmd="pytest tests/test_foo.py")

        ledger.process_receipt(receipt(["k.write", "other.py"]))

        self.assertEqual(ledger.steps[1].status, TaskLedgerStepStatus.PENDING)

    def test_generic_pytest_does_not_satisfy_specific_verify_command(self):
        ledger = MechanicalTaskLedger(target_files=["src/foo.py"], verify_cmd="pytest tests/test_foo.py")

        ledger.process_receipt(receipt(["pytest"]))

        self.assertEqual(ledger.steps[2].status, TaskLedgerStepStatus.PENDING)

    def test_exact_verify_command_satisfies_specific_verify_command(self):
        ledger = MechanicalTaskLedger(target_files=["src/foo.py"], verify_cmd="pytest tests/test_foo.py")

        ledger.process_receipt(receipt(["pytest", "tests/test_foo.py"]))

        self.assertEqual(ledger.steps[2].status, TaskLedgerStepStatus.DONE)


if __name__ == "__main__":
    unittest.main()
