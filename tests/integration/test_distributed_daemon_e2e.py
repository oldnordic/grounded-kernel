import unittest
import tempfile
import threading
import time
from pathlib import Path
from grounded_kernel.daemon import GKHServer
from grounded_kernel.kernel import connect
from grounded_kernel.hardware_lock import gpu_lease

class TestDistributedDaemonE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.workspace = Path(cls.tmpdir.name)
        cls.auth_token = f"e2e_fixture_tok_{98765}"

        cls.server = GKHServer(
            host="127.0.0.1",
            port=0,
            workspace=str(cls.workspace),
            auth_token=cls.auth_token
        )
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.1)
        cls.port = cls.server.server_port
        cls.endpoint = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmpdir.cleanup()

    def test_end_to_end_remote_kernel_workflow(self):
        # Connect to remote daemon via standard connect() entry point
        k_remote = connect(remote=self.endpoint, auth_token=self.auth_token, timeout=10)

        # 1. Write file
        resp_write = k_remote.write("math_engine.py", "def compute(x): return x * 10\n")
        self.assertTrue(resp_write.ok)

        # 2. Read back
        resp_read = k_remote.read("math_engine.py")
        self.assertTrue(resp_read.ok)
        self.assertIn("def compute(x): return x * 10", resp_read.payload.get("content", ""))

        # 3. Forgiving edit
        resp_edit = k_remote.edit("math_engine.py", search="return x * 10", replace="return x * 42")
        self.assertTrue(resp_edit.ok)

        # 4. Remote exec with GPU hardware lock
        with gpu_lease(timeout_seconds=5):
            resp_exec = k_remote.exec("python3 -c 'import math_engine; print(math_engine.compute(2))'")
            self.assertTrue(resp_exec.ok)
            self.assertEqual(resp_exec.payload.get("returncode"), 0)
            self.assertIn("84", resp_exec.payload.get("stdout", ""))
            self.assertTrue(len(resp_exec.receipts) > 0)
            receipt = resp_exec.receipts[0]
            self.assertEqual(receipt.returncode, 0)

if __name__ == "__main__":
    unittest.main()
