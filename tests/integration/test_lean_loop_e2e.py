import unittest
import tempfile
import os
from pathlib import Path
from grounded_kernel import connect
from grounded_kernel.context_graph import MechanicalTaskLedger, TaskLedgerStepStatus
from grounded_kernel.receipts import CommandReceipt

class TestLeanLoopE2E(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmpdir.name)
        
        # Create a sample bug in workspace
        self.src_file = self.workspace / "calculator.py"
        self.src_file.write_text(
            "def calculate(a, b):\n    # Bug: subtracts instead of adds\n    return a - b\n",
            encoding="utf-8"
        )
        
        # Create a verification test script
        self.verify_script = self.workspace / "verify.sh"
        self.verify_script.write_text(
            "python3 -c 'from calculator import calculate; assert calculate(2, 3) == 5, \"Test failed!\"'",
            encoding="utf-8"
        )
        self.verify_script.chmod(0o755)

        self.k = connect(cwd=str(self.workspace))
        self.ledger = MechanicalTaskLedger(
            target_files=["calculator.py"],
            verify_cmd="bash verify.sh"
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_e2e_lean_loop_convergence(self):
        # Initial state
        self.assertFalse(self.ledger.is_ready_for_done())
        
        # Turn 1: Inspect
        read_resp = self.k.read("calculator.py")
        self.assertTrue(read_resp.ok)
        self.assertIn("def calculate", read_resp.payload.get("content", ""))
        self.ledger.process_receipt(read_resp.receipts[0] if read_resp.receipts else "k.read('calculator.py')")
        self.assertEqual(self.ledger.steps[0].status, TaskLedgerStepStatus.DONE)

        # Premature done check must fail
        ready, reason = self.ledger.check_done_validity()
        self.assertFalse(ready)

        # Turn 2: Forgiving Edit
        edit_resp = self.k.edit(
            "calculator.py",
            search="    # Bug: subtracts instead of adds\n    return a - b",
            replace="    # Fixed: adds correctly\n    return a + b"
        )
        self.assertTrue(edit_resp.payload.get("patched"), f"Edit failed: {edit_resp.payload}")
        self.ledger.process_receipt(edit_resp.receipts[0])
        self.assertEqual(self.ledger.steps[1].status, TaskLedgerStepStatus.DONE)

        # Turn 3: Verify Gate
        verify_resp = self.k.exec("bash verify.sh")
        self.assertEqual(verify_resp.payload.get("returncode"), 0)
        self.ledger.process_receipt(verify_resp.receipts[0])
        self.assertEqual(self.ledger.steps[2].status, TaskLedgerStepStatus.DONE)

        # Final Done Check must succeed
        ready, reason = self.ledger.check_done_validity()
        self.assertTrue(ready)
        self.assertIn("All ledger steps verified complete", reason)

        # Pinned card reflects full completion
        card = self.ledger.render_status_card()
        self.assertIn("[x] Step 1", card)
        self.assertIn("[x] Step 2", card)
        self.assertIn("[x] Step 3", card)
        self.assertIn("All steps verified green. Ready to output DONE.", card)

if __name__ == "__main__":
    unittest.main()
