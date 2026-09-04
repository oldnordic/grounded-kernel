import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.evolution.learning_log import EvolutionaryLog
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import connect
from grounded_kernel.receipts import CommandReceipt


class DoneHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        if self.path == "/props":
            body = json.dumps({"default_generation_settings": {"n_ctx": 4096}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        if self.path.endswith("/chat/completions"):
            body = json.dumps({"choices": [{"message": {"content": "DONE"}, "finish_reason": "stop"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class TestCampaignEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), DoneHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kernel = connect(None, cwd=str(self.root), atheneum_db=str(self.root / "atheneum.db"))
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.server.server_address[1]}"
        os.environ["GKH_LLM_API_KEY"] = "test-key"
        os.environ["GKH_LLM_MODEL"] = "scripted"

    def tearDown(self):
        for key in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    def test_builder_marks_wrong_initial_diagnosis(self):
        from grounded_kernel.evaluation import build_campaign_evaluation, write_campaign_evaluation

        receipt = CommandReceipt(
            argv=("pytest", "tests/test_kernel.py"),
            cwd=str(self.root),
            returncode=0,
            stdout="1 passed",
            stderr="",
            started_at="2026-09-04T00:00:00Z",
            duration_ms=5,
        )
        evaluation = build_campaign_evaluation(
            campaign_id="camp1",
            task_statement="fix slow kernel",
            terminal_status="RESOLVED",
            started_at="2026-09-04T00:00:00Z",
            initial_diagnosis="wave32 scheduling regression",
            final_root_cause="redundant activation quantization",
            verification_receipts=[receipt],
            guardrails={"verify_cmd": {"status": "passed"}},
        )

        self.assertFalse(evaluation.diagnosis_correct)
        self.assertIn("wave32 scheduling regression", evaluation.correction)
        path = write_campaign_evaluation(self.root, evaluation)
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["final_root_cause"], "redundant activation quantization")

    def test_driver_writes_evaluation_artifact_on_done(self):
        result = run_agent_loop(
            self.kernel,
            "campaign evaluation smoke",
            session_id="eval_smoke",
            max_turns=1,
            audit_on_done=False,
            auto_evolve=False,
        )

        self.assertEqual(result["status"], "DONE")
        eval_path = Path(result["evaluation_path"])
        self.assertTrue(eval_path.exists())
        stored = json.loads(eval_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["campaign_id"], "eval_smoke")
        self.assertEqual(stored["terminal_status"], "DONE")
        self.assertIn("evaluation", result)

    def test_forever_campaign_writes_evaluation_artifact_on_stop(self):
        (self.root / ".stop_evolution").write_text("stop\n", encoding="utf-8")
        supervisor = SupervisorMetaAgent(learning_log=EvolutionaryLog(self.root / "evolution.db"))

        result = supervisor.evolve_solution_forever(
            self.kernel,
            task_id="forever_eval",
            problem_statement="campaign stop evaluation",
            stop_file=".stop_evolution",
            max_total_iterations=1,
        )

        eval_path = Path(result["evaluation_path"])
        self.assertTrue(eval_path.exists())
        stored = json.loads(eval_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["campaign_id"], "forever_eval")
        self.assertEqual(stored["terminal_status"], "STOPPED_BY_SIGNAL")


if __name__ == "__main__":
    unittest.main()
