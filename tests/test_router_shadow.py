"""Tests for the router_shadow plugin and driver shadow-mode integration."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from grounded_kernel import connect
from grounded_kernel.kernel import Kernel
from grounded_kernel.driver import run_agent_loop
from grounded_kernel.plugins.router_shadow import extract_verb, log_shadow_prediction, _DEFAULT_LOG

class TestRouterShadowUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_path = Path(self.tmp.name) / "shadow_log.jsonl"
        self.saved_log_env = os.environ.get("GKH_ROUTER_SHADOW_LOG")
        self.saved_bin_env = os.environ.get("GKH_ROUTER_PREDICT_BIN")
        os.environ["GKH_ROUTER_SHADOW_LOG"] = str(self.log_path)

    def tearDown(self):
        if self.saved_log_env is None:
            os.environ.pop("GKH_ROUTER_SHADOW_LOG", None)
        else:
            os.environ["GKH_ROUTER_SHADOW_LOG"] = self.saved_log_env

        if self.saved_bin_env is None:
            os.environ.pop("GKH_ROUTER_PREDICT_BIN", None)
        else:
            os.environ["GKH_ROUTER_PREDICT_BIN"] = self.saved_bin_env

    def _make_script(self, body: str) -> Path:
        script = Path(self.tmp.name) / "fake_router.sh"
        script.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
        return script

    def test_extract_verb(self):
        self.assertEqual(extract_verb("k.read(path='foo')"), "read")
        self.assertEqual(extract_verb("res = k.search(pattern='abc')"), "search")
        self.assertEqual(extract_verb("k.patch('file.py', 'a', 'b')"), "patch")
        self.assertEqual(extract_verb("k.calc('2 + 2')"), "calc")
        self.assertEqual(extract_verb("print('hello world')"), None)
        self.assertEqual(extract_verb("# just a comment"), None)

    def test_log_shadow_prediction_success_match(self):
        script = self._make_script('echo \'{"verb": "read", "confidence": 0.85}\'\n')
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)
        k = connect(cwd=self.tmp.name)

        prompt = "Task: read file contents"
        res = log_shadow_prediction(k, prompt, "read", log_path=str(self.log_path))
        self.assertTrue(self.log_path.exists())

        lines = self.log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)

        entry = json.loads(lines[0])
        self.assertIn("ts", entry)
        expected_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
        self.assertEqual(entry["prompt_hash"], expected_hash)
        self.assertEqual(entry["predicted_verb"], "read")
        self.assertEqual(entry["confidence"], 0.85)
        self.assertEqual(entry["actual_verb"], "read")
        self.assertTrue(entry["match"])

    def test_log_shadow_prediction_mismatch(self):
        script = self._make_script('echo \'{"verb": "write", "confidence": 0.72}\'\n')
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)
        k = connect(cwd=self.tmp.name)

        prompt = "Task: search for symbol"
        log_shadow_prediction(k, prompt, "search", log_path=str(self.log_path))

        lines = self.log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertEqual(entry["predicted_verb"], "write")
        self.assertEqual(entry["actual_verb"], "search")
        self.assertFalse(entry["match"])

    def test_log_shadow_prediction_missing_binary_is_silent(self):
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(Path(self.tmp.name) / "nonexistent_bin")
        k = connect(cwd=self.tmp.name)

        # Must not raise
        log_shadow_prediction(k, "some prompt", "read", log_path=str(self.log_path))
        self.assertFalse(self.log_path.exists())

    def test_log_shadow_prediction_error_is_silent(self):
        script = self._make_script("echo 'fatal error' >&2\nexit 1\n")
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)
        k = connect(cwd=self.tmp.name)

        # Nonzero exit must not raise and must not crash
        log_shadow_prediction(k, "some prompt", "read", log_path=str(self.log_path))
        self.assertFalse(self.log_path.exists())

    def test_log_shadow_prediction_malformed_json_is_silent(self):
        script = self._make_script("echo 'not json'\n")
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)
        k = connect(cwd=self.tmp.name)

        # Malformed json must not raise
        log_shadow_prediction(k, "some prompt", "read", log_path=str(self.log_path))
        self.assertFalse(self.log_path.exists())


class ShadowDriverHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        post_body = self.rfile.read(content_len)
        req_data = json.loads(post_body)
        messages = req_data.get("messages", [])
        last_msg = messages[-1]["content"] if messages else ""

        if "DONE claim was rejected" in last_msg or "marker is confirmed" in last_msg:
            resp_content = "The marker is confirmed written.\nDONE"
        elif "test_shadow_turn" in last_msg:
            resp_content = "```python\nk.write('marker.txt', 'executed')\n```\nI wrote the marker file.\nDONE"
        else:
            resp_content = "DONE"

        resp = {"choices": [{"message": {"content": resp_content}}]}
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


class TestDriverShadowIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), ShadowDriverHandler)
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

        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "dummy.db"
        self.db_path.touch()
        self.atheneum_db = Path(self.tmp.name) / "atheneum.db"
        self.atheneum_db.touch()
        self.log_path = Path(self.tmp.name) / "shadow_log.jsonl"
        os.environ["GKH_ROUTER_SHADOW_LOG"] = str(self.log_path)

        self.k = Kernel(
            db=self.db_path,
            project="dummy",
            cwd=self.tmp.name,
            atheneum_db=self.atheneum_db,
            timeout=60,
            gate_timeout=60
        )

    def tearDown(self):
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL", "GKH_ROUTER_SHADOW_LOG", "GKH_ROUTER_PREDICT_BIN"]:
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def _make_script(self, body: str) -> Path:
        script = Path(self.tmp.name) / "fake_router.sh"
        script.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
        return script

    def test_driver_writes_shadow_log_on_executed_verb(self):
        script = self._make_script('echo \'{"verb": "write", "confidence": 0.99}\'\n')
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)

        res = run_agent_loop(self.k, "test_shadow_turn", max_turns=3)
        self.assertEqual(res["status"], "DONE")

        self.assertTrue(self.log_path.exists())
        lines = self.log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)

        entry = json.loads(lines[0])
        self.assertEqual(entry["actual_verb"], "write")
        self.assertEqual(entry["predicted_verb"], "write")
        self.assertEqual(entry["confidence"], 0.99)
        self.assertTrue(entry["match"])

    def test_driver_missing_router_does_not_affect_episode(self):
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(Path(self.tmp.name) / "no_such_binary")

        res = run_agent_loop(self.k, "test_shadow_turn", max_turns=3)
        self.assertEqual(res["status"], "DONE")

    def test_driver_garbage_router_output_does_not_affect_episode(self):
        script = self._make_script('echo "GARBAGE NOT JSON"\nexit 1\n')
        os.environ["GKH_ROUTER_PREDICT_BIN"] = str(script)

        res = run_agent_loop(self.k, "test_shadow_turn", max_turns=3)
        self.assertEqual(res["status"], "DONE")
