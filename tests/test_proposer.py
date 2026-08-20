"""Tests for the proposer."""

from __future__ import annotations

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from grounded_kernel import connect

ATHENEUM_DB = Path("/home/feanor/.atheneum/atheneum.db")
MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")

needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and MAGELLAN_DB.exists(), 
    "atheneum DB or magellan DB missing"
)

class ProposerFixtureHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len)
        data = json.loads(body)
        messages = data.get("messages", [])
        last_msg = messages[-1]["content"] if messages else ""
        
        if "bad_json" in last_msg:
            resp_content = "Not a JSON"
        elif "none_regressions" in last_msg:
            resp_content = json.dumps({
                "skill_name": "test_skill",
                "recipe": [{"verb": "investigate", "args": {"symbol": "AgentLoop"}}],
                "manifest": {
                    "edited_components": ["AgentLoop"],
                    "intended_effect": "fix",
                    "expected_regressions": "none"
                }
            })
        else:
            resp_content = json.dumps({
                "skill_name": "good_test_skill",
                "recipe": [{"verb": "investigate", "args": {"symbol": "Kernel"}}],
                "manifest": {
                    "edited_components": ["Kernel"],
                    "intended_effect": "Improve investigate",
                    "expected_regressions": "none - we only added new options and didn't touch existing logic"
                }
            })
            
        resp = {
            "choices": [{"message": {"content": resp_content}}]
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


@needs_atheneum_db
class TestProposer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), ProposerFixtureHandler)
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
        self.digest_id = f"test_digest_{int(time.time() * 1000)}"
        
        # Create a mock digest in Atheneum DB
        digest_record = {
            "digest_id": self.digest_id,
            "categories": [
                {
                    "cluster_key": "agent_loop:FAIL:test:timeout_bad_json",
                    "label": "Timeout in tests",
                    "source_trace_ids": ["s1@1"]
                }
            ]
        }
        
        # Use atheneum memory-store directly via kernel._run
        out = []
        self.k._run(
            [
                "atheneum",
                "memory-store",
                str(self.k._atheneum_db),
                f"digest_{self.digest_id}",
                json.dumps(digest_record),
                "--scope",
                "session"
            ],
            out
        )

    def tearDown(self):
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"]:
            os.environ.pop(k, None)

    def test_degraded_mode_no_env_vars(self):
        os.environ.pop("GKH_LLM_BASE_URL", None)
        resp = self.k.propose_edits(self.digest_id)
        self.assertTrue(resp.payload["degraded_mode"])
        self.assertIn("auto_fix_", resp.payload["skill_name"])
        
    def test_degraded_mode_bad_json(self):
        # Digest name trigger for bad JSON is in the cluster key
        resp = self.k.propose_edits(self.digest_id)
        self.assertTrue(resp.payload["degraded_mode"])

    def test_degraded_mode_explicit_none_regression(self):
        # Modify the digest to trigger the none_regressions branch
        digest_record = {
            "digest_id": f"{self.digest_id}_none",
            "categories": [
                {
                    "cluster_key": "agent_loop:FAIL:test:none_regressions",
                    "label": "Trigger none regression",
                    "source_trace_ids": ["s1@1"]
                }
            ]
        }
        self.k._run(
            [
                "atheneum",
                "memory-store",
                str(self.k._atheneum_db),
                f"digest_{self.digest_id}_none",
                json.dumps(digest_record),
                "--scope",
                "session"
            ],
            []
        )
        resp = self.k.propose_edits(f"{self.digest_id}_none")
        self.assertTrue(resp.payload["degraded_mode"])

    def test_llm_path_good_proposal(self):
        # Modify the digest to trigger the good path
        digest_record = {
            "digest_id": f"{self.digest_id}_good",
            "categories": [
                {
                    "cluster_key": "agent_loop:FAIL:test:good_run",
                    "label": "Good run",
                    "source_trace_ids": ["s1@1"]
                }
            ]
        }
        self.k._run(
            [
                "atheneum",
                "memory-store",
                str(self.k._atheneum_db),
                f"digest_{self.digest_id}_good",
                json.dumps(digest_record),
                "--scope",
                "session"
            ],
            []
        )
        resp = self.k.propose_edits(f"{self.digest_id}_good")
        self.assertFalse(resp.payload["degraded_mode"])
        self.assertEqual(resp.payload["skill_name"], "good_test_skill")

    def test_invariant_cannot_reach_verified_without_gates(self):
        resp = self.k.propose_edits(self.digest_id)
        skill_name = resp.payload["skill_name"]
        
        # skill was learned, let's verify its status is NOT verified
        list_resp = self.k.list_skills(budget=5000)
        for skill in list_resp.payload["skills"]:
            if skill["name"] == skill_name:
                self.assertNotEqual(skill["status"], "verified")
                break
        else:
            self.fail("Skill was not found in the list.")

if __name__ == "__main__":
    unittest.main()
