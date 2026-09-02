import unittest
import tempfile
import threading
import time
from pathlib import Path
from grounded_kernel.daemon import GKHServer
from grounded_kernel.remote import RemoteKernelProxy
from grounded_kernel.kernel import Kernel

class TestRemoteRPC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.workspace = Path(cls.tmpdir.name)
        (cls.workspace / "sample.txt").write_text("hello world from remote\n", encoding="utf-8")

        cls.auth_token = f"test_fixture_tok_{12345}"
        cls.server = GKHServer(
            host="127.0.0.1",
            port=0,  # OS assigned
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

    def setUp(self):
        (self.workspace / "sample.txt").write_text("hello world from remote\n", encoding="utf-8")

    def test_remote_read_and_exec(self):
        client = RemoteKernelProxy(
            endpoint=self.endpoint,
            auth_token=self.auth_token,
            timeout=5
        )
        # 1. Test remote read
        resp_read = client.read("sample.txt")
        self.assertTrue(resp_read.ok)
        self.assertIn("hello world from remote", resp_read.payload.get("content", ""))

        # 2. Test remote exec
        resp_exec = client.exec("echo 'RPC LIVE'", budget=100)
        self.assertTrue(resp_exec.ok)
        self.assertEqual(resp_exec.payload.get("returncode"), 0)
        self.assertIn("RPC LIVE", resp_exec.payload.get("stdout", ""))
        self.assertTrue(len(resp_exec.receipts) > 0)

    def test_remote_patch_matches_local_kernel_signature(self):
        client = RemoteKernelProxy(
            endpoint=self.endpoint,
            auth_token=self.auth_token,
            timeout=5
        )
        resp = client.patch("sample.txt", target="hello world", replacement="patched world")
        self.assertTrue(resp.ok)
        self.assertTrue(resp.payload.get("patched"))
        self.assertIn("patched world", (self.workspace / "sample.txt").read_text(encoding="utf-8"))

    def test_auth_rejection(self):
        bad_client = RemoteKernelProxy(
            endpoint=self.endpoint,
            auth_token="wrong-token",
            timeout=5
        )
        with self.assertRaises(PermissionError):
            bad_client.read("sample.txt")

if __name__ == "__main__":
    unittest.main()
