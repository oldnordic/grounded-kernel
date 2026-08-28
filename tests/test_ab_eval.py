import os
import json
import sqlite3
import unittest
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import tempfile
from pathlib import Path

# Add src to path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from grounded_kernel.ab_eval import run_raw, run_harness, TASKS, cmd_run, cmd_report
from grounded_kernel.kernel import connect

class FixtureHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        post_body = self.rfile.read(content_len)
        try:
            req_data = json.loads(post_body)
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            return
            
        messages = req_data.get("messages", [])
        
        content = ""
        if len(messages) == 2:
            # First turn: both raw and harness send system + user
            # We output something that doesn't trigger DONE, but includes a Python block
            content = "Let me check.\n```python\nprint('atheneum.db')\n```"
        else:
            # Second turn (harness only): we output the answer and DONE
            content = "The answer is atheneum.db.\nDONE"

        resp = {
            "choices": [
                {
                    "message": {
                        "content": content
                    }
                }
            ]
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


class TestABEVal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), FixtureHandler)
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
        os.environ["GKH_LLM_API_KEY"] = "super_secret_test_key_123"
        os.environ["GKH_LLM_MODEL"] = "test-model"
        
        self.cwd = str(Path(__file__).parent.parent)
        # Kernel fixture: a valid (header-correct, zero-table) SQLite DB in a
        # temp dir, connected by explicit path. Never touch the real
        # $HOME/.magellan — touching a 0-byte grounded-kernel.db there poisons
        # connect() for every other test on machines without a real index
        # (CI red 2026-08-28: ~120 cascading errors from one touch()).
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "gkh-test.db"
        # sqlite3 only writes the header on the first transaction — a bare
        # connect/close leaves a 0-byte file, which connect() rightly rejects.
        init_conn = sqlite3.connect(self.db_path)
        init_conn.execute("CREATE TABLE _init (id INTEGER)")
        init_conn.close()
        self.k = connect(str(self.db_path), cwd=self.cwd)

    def tearDown(self):
        self.tmp_dir.cleanup()
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"]:
            os.environ.pop(k, None)

    def test_run_raw(self):
        task = {"id": "test", "statement": "What is the default DB?", "expected": "atheneum.db"}
        res = run_raw(task, max_tokens=100)
        # In raw mode, it gets the 1st turn response: "Let me check... print('atheneum.db')"
        # Since 'atheneum.db' is in the text, it will count as success.
        self.assertTrue(res["success"])
        self.assertFalse(res["wrong_claim"])

    def test_run_harness(self):
        task = {"id": "test", "statement": "What is the default DB?", "expected": "atheneum.db"}
        res = run_harness(task, max_tokens=100, k=self.k)
        # Harness loops, executes the code, and gets the 2nd turn response which has "DONE".
        self.assertTrue(res["success"])
        self.assertIn("DONE", res["transcript"])

    def test_cmd_run_and_report(self):
        import argparse
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "results.jsonl"
            
            # Limit to 1 task for fast test
            args = argparse.Namespace(
                command="run", 
                output=str(out_file), 
                seed=42, 
                limit=1, 
                max_tokens=100
            )
            cmd_run(args)
            
            self.assertTrue(out_file.exists())
            lines = out_file.read_text().strip().split('\n')
            self.assertEqual(len(lines), 2)  # 1 raw, 1 harness
            
            # Now test report
            rep_args = argparse.Namespace(
                command="report",
                input=str(out_file)
            )
            # Just ensure it doesn't crash
            cmd_report(rep_args)

    def test_cmd_evolve(self):
        import argparse
        from grounded_kernel.ab_eval import cmd_evolve

        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "eval_results.jsonl"
            # Write 1 failed harness record
            failed_rec = {
                "task_id": "task_llm_function",
                "condition": "harness",
                "success": False,
                "wrong_claim": True,
                "tokens": 450,
                "error": "Model failed to find function name",
                "transcript": "Tried investigate('unknown') and failed",
            }
            out_file.write_text(json.dumps(failed_rec) + "\n", encoding="utf-8")

            ev_args = argparse.Namespace(
                command="evolve",
                input=str(out_file),
                limit=1,
            )
            cmd_evolve(ev_args)

