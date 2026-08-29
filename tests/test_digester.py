"""Tests for the digester."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from grounded_kernel import connect
from grounded_kernel.digester import _cluster_failures
from grounded_kernel.ledger import _compute_entry_hash

# HOME-relative so the paths follow whatever HOME the runner uses.
ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"
MAGELLAN_DB = Path.home() / ".magellan" / "magellan" / "magellan.db"

needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and MAGELLAN_DB.exists() and shutil.which("atheneum"),
    "atheneum CLI/DB or magellan DB missing"
)


class DigesterFixtureHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        self.rfile.read(content_len)
        resp = {
            "choices": [{"message": {"content": "summary_label"}}]
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


@needs_atheneum_db
class TestDigester(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), DigesterFixtureHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever)
        cls.server_thread.daemon = True
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.port}"
        os.environ["GKH_LLM_API_KEY"] = "super_secret_test_key"
        os.environ["GKH_LLM_MODEL"] = "test-model"
        
        self.k = connect(str(MAGELLAN_DB), cwd=".")
        import time
        self.session_id_1 = f"test_s1_{int(time.time() * 1000)}"
        self.session_id_2 = f"test_s2_{int(time.time() * 1000)}"

    def tearDown(self):
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"]:
            os.environ.pop(k, None)

    def test_clustering_rules(self):
        # We append a FAIL entry and a PASS entry.
        r1 = self.k.ledger_append(
            self.session_id_1, "agent_loop", "FAIL", {"error_class": "timeout", "failing_gate": "test", "messages": [{"role": "user", "content": "error"}]}, []
        )
        self.assertTrue(r1["appended"])
        
        # Second session, same error class and failing gate
        r2 = self.k.ledger_append(
            self.session_id_2, "agent_loop", "FAIL", {"error_class": "timeout", "failing_gate": "test", "messages": [{"role": "user", "content": "error2"}]}, []
        )
        self.assertTrue(r2["appended"])
        
        # Third session, PASS
        r3 = self.k.ledger_append(
            self.session_id_1, "agent_loop", "PASS", {}, []
        )
        self.assertTrue(r3["appended"])
        
        clusters = _cluster_failures(self.k, [self.session_id_1, self.session_id_2])
        key = "agent_loop:FAIL:test:timeout"
        self.assertIn(key, clusters)
        self.assertEqual(len(clusters[key]), 2)
        
        # Verify digest_failures works end-to-end
        digest_id = f"test_digest_{self.session_id_1}"
        resp = self.k.digest_failures(digest_id)
        
        self.assertEqual(resp.payload["digest_id"], digest_id)
        self.assertGreaterEqual(resp.payload["categories_count"], 1)

if __name__ == "__main__":
    unittest.main()
