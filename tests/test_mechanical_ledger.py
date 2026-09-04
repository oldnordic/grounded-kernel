import unittest
from grounded_kernel.receipts import CommandReceipt
from grounded_kernel.context_graph import MechanicalTaskLedger, TaskLedgerStepStatus

class TestMechanicalTaskLedger(unittest.TestCase):
    def setUp(self):
        self.ledger = MechanicalTaskLedger(
            target_files=["src/backend_hip.rs"],
            verify_cmd="cargo test --lib"
        )

    def test_initial_state_pending(self):
        self.assertEqual(len(self.ledger.steps), 3)
        self.assertEqual(self.ledger.steps[0].name, "inspect_target")
        self.assertEqual(self.ledger.steps[0].status, TaskLedgerStepStatus.PENDING)
        self.assertEqual(self.ledger.steps[1].name, "apply_patch")
        self.assertEqual(self.ledger.steps[1].status, TaskLedgerStepStatus.PENDING)
        self.assertEqual(self.ledger.steps[2].name, "verify_gate")
        self.assertEqual(self.ledger.steps[2].status, TaskLedgerStepStatus.PENDING)
        self.assertFalse(self.ledger.is_ready_for_done())

    def test_receipt_driven_transitions(self):
        # Step 1: Read/Inspect
        read_receipt = CommandReceipt(
            argv=("cat", "src/backend_hip.rs"),
            cwd="/tmp",
            returncode=0,
            stdout="2766: hipMalloc failed",
            stderr="",
            started_at="2026-08-31T22:00:00Z",
            duration_ms=5,
        )
        self.ledger.process_receipt(read_receipt)
        self.assertEqual(self.ledger.steps[0].status, TaskLedgerStepStatus.DONE)
        self.assertEqual(self.ledger.steps[1].status, TaskLedgerStepStatus.IN_PROGRESS)

        # Step 2: Patch
        patch_receipt = CommandReceipt(
            argv=("k.patch", "src/backend_hip.rs"),
            cwd="/tmp",
            returncode=0,
            stdout="patched",
            stderr="",
            started_at="2026-08-31T22:00:01Z",
            duration_ms=10,
        )
        self.ledger.process_receipt(patch_receipt)
        self.assertEqual(self.ledger.steps[1].status, TaskLedgerStepStatus.DONE)
        self.assertEqual(self.ledger.steps[2].status, TaskLedgerStepStatus.IN_PROGRESS)

        # Step 3: Verify
        verify_receipt = CommandReceipt(
            argv=("cargo", "test", "--lib"),
            cwd="/tmp",
            returncode=0,
            stdout="test result: ok. 10 passed",
            stderr="",
            started_at="2026-08-31T22:00:02Z",
            duration_ms=500,
        )
        self.ledger.process_receipt(verify_receipt)
        self.assertEqual(self.ledger.steps[2].status, TaskLedgerStepStatus.DONE)
        self.assertTrue(self.ledger.is_ready_for_done())

    def test_pinned_status_card_format(self):
        read_receipt = CommandReceipt(
            argv=("cat", "src/backend_hip.rs"),
            cwd="/tmp",
            returncode=0,
            stdout="code",
            stderr="",
            started_at="2026-08-31T22:00:00Z",
            duration_ms=5,
        )
        self.ledger.process_receipt(read_receipt)
        card = self.ledger.render_status_card()
        self.assertIn("[GCOT ACTIVE TASK LEDGER]", card)
        self.assertIn("[x] Step 1: Inspect target (src/backend_hip.rs)", card)
        self.assertIn("[ ] Step 2: Apply code changes", card)
        self.assertIn("Steer: Step 1 verified. Next focus: Apply code changes.", card)

    def test_premature_done_rejection(self):
        ready, reason = self.ledger.check_done_validity()
        self.assertFalse(ready)
        self.assertIn("Verification gate has not succeeded", reason)

if __name__ == "__main__":
    unittest.main()
