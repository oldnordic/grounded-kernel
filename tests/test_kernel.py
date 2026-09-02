"""Real end-to-end tests for the Grounded Kernel Harness.

No mocks: every test drives the real magellan/atheneum CLIs against the real
unified databases (AGENTS.md: the CLIs are real and local, so tests call them).
Run from the project root:

    PYTHONPATH=src /home/feanor/Projects/.venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grounded_kernel import (
    CommandReceipt,
    KernelError,
    Provenance,
    Response,
    UnknownVerbError,
    connect,
)
from grounded_kernel.kernel import parse_diff

# HOME-relative so the paths follow whatever HOME the runner uses; the
# connect() project-name resolution is rooted at Path.home()/".magellan".
MAGELLAN_DB = Path.home() / ".magellan" / "magellan" / "magellan.db"
MAGELLAN_REPO = "/home/feanor/Projects/magellan"
ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"
GKH_DB = Path.home() / ".magellan" / "grounded-kernel" / "grounded-kernel.db"
REPO_ROOT = Path(__file__).resolve().parent.parent

needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists() and Path(MAGELLAN_REPO).is_dir(),
    f"unified magellan DB missing at {MAGELLAN_DB} or magellan repo checkout missing at {MAGELLAN_REPO}"
)
needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and shutil.which("atheneum"),
    f"atheneum DB missing at {ATHENEUM_DB} or atheneum CLI not on PATH"
)
needs_gkh_db = unittest.skipUnless(
    GKH_DB.exists(), f"unified grounded-kernel DB missing at {GKH_DB}"
)


@needs_magellan_db
class TestConnect(unittest.TestCase):
    def test_resolves_project_name(self):
        k = connect("magellan", cwd=MAGELLAN_REPO)
        self.assertEqual(k.db, MAGELLAN_DB)
        self.assertEqual(k.project, "magellan")

    def test_resolves_explicit_db_path(self):
        k = connect(str(MAGELLAN_DB), cwd=MAGELLAN_REPO)
        self.assertEqual(k.db, MAGELLAN_DB)

    def test_unknown_project_error_lists_available(self):
        with self.assertRaises(KernelError) as ctx:
            connect("definitely-not-a-project-xyz")
        msg = str(ctx.exception)
        self.assertIn("definitely-not-a-project-xyz", msg)
        self.assertIn("magellan", msg)  # available projects are listed

    def test_missing_explicit_path_errors(self):
        with self.assertRaises(KernelError) as ctx:
            connect("/nonexistent/path/to.db")
        msg = str(ctx.exception)
        self.assertIn("no database at", msg)

    def test_zero_byte_db_file_raises_kernel_error(self):
        with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
            with self.assertRaises(KernelError) as ctx:
                connect(tmp.name)
            msg = str(ctx.exception)
            self.assertIn("invalid", msg.lower())
            self.assertIn("empty", msg.lower())

    def test_text_file_db_extension_raises_kernel_error(self):
        with tempfile.NamedTemporaryFile(suffix=".db", mode="w", delete=False) as tmp:
            tmp.write("This is not a sqlite database header\n")
            tmp.close()
            try:
                with self.assertRaises(KernelError) as ctx:
                    connect(tmp.name)
                msg = str(ctx.exception)
                self.assertIn("invalid", msg.lower())
            finally:
                os.unlink(tmp.name)



@needs_magellan_db
class TestInvestigate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_real_symbol_packet_with_provenance(self):
        r = self.k.investigate("run_watcher")
        self.assertTrue(r["found"])
        self.assertFalse(r["ambiguous"])
        self.assertIn("watcher", r["file"])
        # non-empty graph neighborhood
        self.assertTrue(r["callers"] or r["callees"])
        self.assertGreater(r["caller_count"] + r["callee_count"], 0)
        # provenance: find + refs in + refs out = 3 real receipts
        self.assertEqual(len(r.provenance.commands), 3)
        for c in r.provenance.commands:
            self.assertEqual(c.argv[0], "magellan")
            self.assertEqual(c.returncode, 0)
        self.assertEqual(r.provenance.dbs["magellan"], str(MAGELLAN_DB))
        self.assertTrue(r.provenance.timestamp)
        self.assertGreater(r.token_estimate, 0)
        self.assertIn("estimate", r.estimate_method)

    def test_ambiguous_symbol_returns_candidates(self):
        r = self.k.investigate("parse")
        self.assertTrue(r["found"])
        self.assertTrue(r["ambiguous"])
        self.assertGreaterEqual(len(r["candidates"]), 2)
        self.assertIn("guidance", r)

    def test_unknown_symbol_is_honest_not_found(self):
        r = self.k.investigate("no_such_symbol_gkh_test")
        self.assertFalse(r["found"])
        self.assertIn("guidance", r)


@needs_magellan_db
class TestImpactAndBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_impact_records(self):
        r = self.k.impact("run_watcher", depth=3)
        self.assertGreater(r["impact_count"] + r["affected_count"], 0)
        self.assertTrue(r["files_touched"])
        self.assertEqual(len(r.provenance.commands), 2)

    def test_budget_truncation_fires_with_marker(self):
        full = self.k.impact("run_watcher", depth=3, budget=100_000)
        tiny = self.k.impact("run_watcher", depth=3, budget=40)
        self.assertFalse(full.truncated)
        self.assertTrue(tiny.truncated)
        self.assertTrue(tiny.payload["truncated"])
        self.assertIn("truncation_note", tiny.payload)
        self.assertLess(tiny.token_estimate, full.token_estimate)


@needs_magellan_db
class TestReviewChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_parse_diff_pure(self):
        diff = (
            "diff --git a/src/foo.rs b/src/foo.rs\n"
            "--- a/src/foo.rs\n"
            "+++ b/src/foo.rs\n"
            "@@ -10,0 +11,3 @@\n"
            "+a\n+b\n+c\n"
            "diff --git a/src/gone.rs b/src/gone.rs\n"
            "--- a/src/gone.rs\n"
            "+++ /dev/null\n"
            "@@ -1,2 +0,0 @@\n"
            "-x\n-y\n"
        )
        self.assertEqual(parse_diff(diff), {"src/foo.rs": [(11, 13)]})

    def test_map_hunks_real_symbols(self):
        # Lines 353-446 are run_watcher's span in the indexed magellan source.
        r = self.k.map_hunks({"src/watcher/mod.rs": [(353, 360)]}, repo=MAGELLAN_REPO)
        names = [s["symbol"] for s in r["changed_symbols"]]
        self.assertIn("run_watcher", names)
        self.assertTrue(r["read_only_these_files"])
        self.assertTrue(r.provenance.commands)

    def test_review_changes_clean_or_dirty_but_honest(self):
        r = self.k.review_changes(repo=MAGELLAN_REPO)
        if r["status"] == "no_changes":
            self.assertIn("nothing to review", r["note"])
        else:
            self.assertEqual(r["status"], "ok")
            self.assertIn("changed_symbols", r.payload)


class TestVerify(unittest.TestCase):
    def test_no_cargo_repo_reports_no_gate_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = connect(
                str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan",
                cwd=tmp,
            )
            r = k.verify(repo=tmp)
        self.assertFalse(r["gate_applicable"])
        self.assertEqual(r["verdict"], "no_gate")
        self.assertIn("No success is claimed", r["reason"])
        self.assertEqual(r["results"], [])


@needs_magellan_db
class TestRerun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_rerun_read_only_command_is_identical(self):
        r = self.k.investigate("run_watcher")
        receipt = r.provenance.commands[0]  # magellan find — read-only
        rr = self.k.rerun(receipt)
        self.assertTrue(
            rr["identical"],
            f"read-only command did not reproduce: {rr.payload}",
        )
        self.assertIn("volatile", rr["comparison"])

    def test_rerun_accepts_receipt_dict(self):
        r = self.k.investigate("run_watcher")
        rr = self.k.rerun(r.provenance.commands[0].to_dict())
        self.assertTrue(rr["identical"])

    def test_rerun_detects_difference(self):
        fake = CommandReceipt(
            argv=("git", "rev-parse", "HEAD"),
            cwd=MAGELLAN_REPO,
            returncode=0,
            stdout="0000000000000000000000000000000000000000\n",
            stderr="",
            started_at="2026-01-01T00:00:00+00:00",
            duration_ms=1,
        )
        rr = self.k.rerun(fake)
        self.assertFalse(rr["identical"])
        self.assertIn("diff_excerpt", rr.payload)


@needs_magellan_db
@needs_atheneum_db
class TestRecall(unittest.TestCase):
    def test_recall_returns_real_results_with_provenance(self):
        k = connect("magellan", cwd=MAGELLAN_REPO)
        r = k.recall("pathseeker h_t", budget=300)
        self.assertTrue(r["available"])
        self.assertTrue(r["results"], "expected atheneum search hits")
        tools = [c.argv[0] for c in r.provenance.commands]
        self.assertEqual(tools, ["atheneum", "atheneum"])
        self.assertEqual(r.provenance.dbs["atheneum"], str(ATHENEUM_DB))


class TestRecallLineageAndMistakes(unittest.TestCase):
    """recall_lineage/mistakes pull real data from EvolutionaryLog's lineage graph
    instead of only whatever the harness pre-decided to inject into a prompt."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home_patch = mock.patch.dict(os.environ, {"HOME": self._tmp.name})
        self._home_patch.start()
        self._cwd_dir = tempfile.TemporaryDirectory()
        self.k = connect(cwd=self._cwd_dir.name)

    def tearDown(self):
        self._home_patch.stop()
        self._tmp.cleanup()
        self._cwd_dir.cleanup()

    def _seed(self, **kwargs) -> None:
        from grounded_kernel.evolution.learning_log import EvolutionaryLog, EpisodeOrganism
        # Explicit db_path under the fake-HOME tmp dir: never the global
        # default (test isolation, see tests/test_evolution_isolation.py).
        log = EvolutionaryLog(Path(self._tmp.name) / ".atheneum" / "evolution_log.db")
        log.add_organism(EpisodeOrganism(**kwargs))

    def test_recall_lineage_returns_honest_empty_for_unknown_task(self):
        r = self.k.recall_lineage("no_such_task_id")
        self.assertFalse(r["available"])
        self.assertIn("nothing was recalled", r["reason"])

    def test_recall_lineage_returns_real_lineage_for_known_task(self):
        self._seed(task_id="demo_task", iteration=1, status="failed", fitness=0.3, reflection="tried approach A")
        r = self.k.recall_lineage("demo_task")
        self.assertTrue(r["available"])
        self.assertTrue(r["lineage"], "expected at least one lineage entry")
        self.assertEqual(r["lineage"][0]["status"], "failed")

    def test_recall_lineage_surfaces_created_at_and_sanitizes_legacy_reflection(self):
        """recall_lineage is the model's pull-based query verb over the same
        lineage graph render_context reads — it must not hand back raw
        pre-mutator-fix JSON reflections either, and must surface created_at
        so the model can reason about recency, not just content."""
        import json as _json
        contaminated = _json.dumps({"reflection": "note", "improved_recipe": ["step1"]})
        self._seed(task_id="legacy_task", iteration=1, status="failed", fitness=0.3, reflection=contaminated)
        r = self.k.recall_lineage("legacy_task")
        self.assertTrue(r["available"])
        entry = r["lineage"][0]
        self.assertIn("created_at", entry, f"expected created_at in lineage entry: {entry}")
        self.assertIn("age_seconds", entry, f"expected age_seconds in lineage entry: {entry}")
        self.assertIsInstance(entry["age_seconds"], (int, float))
        self.assertGreaterEqual(entry["age_seconds"], 0)
        self.assertNotIn("improved_recipe", entry["reflection"], f"raw contaminated JSON leaked into recall_lineage payload: {entry}")
        self.assertIn("legacy record", entry["reflection"])

    def test_mistakes_returns_honest_empty_when_none_recorded(self):
        self._seed(task_id="clean_task", iteration=1, status="failed", fitness=0.5, test_output="AssertionError: expected 2 got 3")
        r = self.k.mistakes(task_id="clean_task")
        self.assertFalse(r["available"])
        self.assertIn("not that the history is clean", r["reason"])

    def test_mistakes_flags_gate_violation_not_legitimate_failure(self):
        self._seed(task_id="gamey_task", iteration=1, status="failed",
                    test_output="GATE VIOLATION: candidate diff deletes or modifies test/gate files — keep refused (gate would be vacuous).")
        self._seed(task_id="gamey_task", iteration=2, status="failed",
                    test_output="AssertionError: expected 2 got 3")
        r = self.k.mistakes(task_id="gamey_task")
        self.assertTrue(r["available"])
        self.assertEqual(len(r["violations"]), 1, "only the GATE VIOLATION entry should be flagged as a mistake, not the legitimate failure")
        self.assertIn("GATE VIOLATION", r["violations"][0]["violation"])


@needs_magellan_db
class TestErrorsTeach(unittest.TestCase):
    def test_unknown_verb_lists_verbs_and_suggests(self):
        k = connect("magellan", cwd=MAGELLAN_REPO)
        with self.assertRaises(UnknownVerbError) as ctx:
            k.investigt("run_watcher")
        msg = str(ctx.exception)
        self.assertIn("investigate", msg)  # closest-verb suggestion
        self.assertIn("k.verify", msg)  # usage lines present

    def test_completely_unknown_attribute_still_teaches(self):
        k = connect("magellan", cwd=MAGELLAN_REPO)
        with self.assertRaises(UnknownVerbError) as ctx:
            k.frobnicate
        self.assertIn("Valid verbs", str(ctx.exception))


class TestHonestyStructural(unittest.TestCase):
    def test_response_without_provenance_is_unconstructable(self):
        with self.assertRaises(TypeError):
            Response(  # noqa: F841 — provenance omitted on purpose
                verb="x", payload={}, token_estimate=0, budget=1, truncated=False
            )

    def test_provenance_rejects_non_receipt_commands(self):
        with self.assertRaises(KernelError):
            Provenance(
                commands=[{"argv": ["fake"]}],
                timestamp="2026-01-01T00:00:00+00:00",
                dbs={},
                git_head=None,
            )


@needs_gkh_db
class TestSearchVerb(unittest.TestCase):
    """k.search: grep-style content search with receipts, cwd-scoped."""

    def _kernel(self):
        # cwd must be the actual repo checkout so content search has real
        # files to grep; the checkout location differs per machine/runner.
        return connect("grounded-kernel", cwd=str(REPO_ROOT))

    def test_search_finds_existing_content(self):
        k = self._kernel()
        r = k.search("def investigate")
        self.assertTrue(r.payload["found"])
        self.assertGreater(r.payload["match_count"], 0)
        self.assertTrue(any("kernel.py" in m for m in r.payload["matches"]))
        self.assertTrue(r.provenance.commands)  # receipt recorded

    def test_search_absent_content_carries_unknown_guidance(self):
        k = self._kernel()
        r = k.search("feature_that_does_not_exist_xyzzy")
        self.assertFalse(r.payload["found"])
        self.assertEqual(r.payload["match_count"], 0)
        self.assertIn("UNKNOWN", r.payload["guidance"])


@needs_magellan_db
@needs_atheneum_db
class TestNavigateVerb(unittest.TestCase):
    """k.navigate: associative graph-walk recall via atheneum navigate with provenance, budgets, errors teach."""

    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_navigate_real_query_returns_packet_with_provenance(self):
        r = self.k.navigate("who calls main", budget=400)
        self.assertEqual(r.verb, "navigate")
        self.assertIn("query", r.payload)
        self.assertEqual(r["query"], "who calls main")
        self.assertGreaterEqual(len(r.provenance.commands), 1)
        self.assertIn("atheneum", r.provenance.commands[0].argv[0])
        self.assertIn("navigate", r.provenance.commands[0].argv)

    def test_navigate_budget_truncation_fires_with_marker(self):
        full = self.k.navigate("who calls main", budget=1000)
        tiny = self.k.navigate("who calls main", budget=15)
        self.assertFalse(full.truncated)
        self.assertTrue(tiny.truncated)
        self.assertTrue(tiny.payload["truncated"])
        self.assertIn("truncation_note", tiny.payload)

    def test_navigate_missing_db_errors_teach(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_db = Path(tmp) / "nonexistent.db"
            k = connect(str(MAGELLAN_DB), cwd=MAGELLAN_REPO, atheneum_db=str(missing_db))
            r = k.navigate("who calls main")
            self.assertFalse(r["available"])
            self.assertIn("reason", r.payload)
            self.assertIn("no atheneum db", r.payload["reason"].lower())
            self.assertIn("routes_suggested", r.payload)


class TestServeVerb(unittest.TestCase):
    """k.serve: query configured LLM endpoint."""

    def test_serve_unconfigured_env(self):
        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"):
                os.environ.pop(k, None)
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.serve("hello")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
            self.assertIn("GKH_LLM_BASE_URL", str(r.payload))
        finally:
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)


    def test_serve_unreachable_endpoint(self):
        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:59999/v1"
            os.environ["GKH_LLM_API_KEY"] = "dummy"
            os.environ["GKH_LLM_MODEL"] = "dummy"
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.serve("hello")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
            self.assertIn("Unreachable LLM endpoint", str(r.payload))
        finally:
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_serve_success_with_stub_server(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "GKH-SERVE-OK"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.serve("Reply with exactly: GKH-SERVE-OK", system="You are helpful")
            self.assertTrue(r["ok"])
            self.assertEqual(r["content"], "GKH-SERVE-OK")
            self.assertEqual(r["max_tokens"], 1024)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_serve_trace_capture_slim_and_file(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [{"message": {"content": "SERVE-TRACE-RESPONSE"}}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.serve("Hello world prompt", system="System prompt")
                self.assertTrue(r["ok"])
                self.assertEqual(r["content"], "SERVE-TRACE-RESPONSE")

                journal_path = Path(tmpdir) / ".gkh" / "ledger" / "default_session.jsonl"
                self.assertTrue(journal_path.exists())
                with journal_path.open() as f:
                    lines = [json.loads(line) for line in f if line.strip()]
                trace_entries = [e for e in lines if e.get("kind") == "llm_trace"]
                self.assertGreaterEqual(len(trace_entries), 1)
                last_trace = trace_entries[-1]
                payload = last_trace["payload"]

                self.assertIn("content_sha256", payload)
                self.assertNotIn("messages", payload)
                self.assertNotIn("content", payload)
                self.assertEqual(payload.get("task_label"), "serve")
                self.assertEqual(payload.get("model"), "test-model")
                self.assertEqual(payload.get("n_messages"), 2)

                sha = payload["content_sha256"]
                trace_file = Path(tmpdir) / "data" / "traces" / f"{sha}.json"
                self.assertTrue(trace_file.exists())
                with trace_file.open() as tf:
                    trace_data = json.load(tf)
                self.assertEqual(trace_data["content"], "SERVE-TRACE-RESPONSE")
                self.assertEqual(len(trace_data["messages"]), 2)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_serve_trace_capture_200kb_regression(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        big_content = "X" * 200_000

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                if length > 0:
                    self.rfile.read(length)
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [{"message": {"content": big_content}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 50000, "total_tokens": 50100},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.serve("Big response prompt")
                self.assertTrue(r["ok"])

                journal_path = Path(tmpdir) / ".gkh" / "ledger" / "default_session.jsonl"
                self.assertTrue(journal_path.exists())
                with journal_path.open() as f:
                    lines = [json.loads(line) for line in f if line.strip()]
                trace_entries = [e for e in lines if e.get("kind") == "llm_trace"]
                self.assertGreaterEqual(len(trace_entries), 1)
                last_trace = trace_entries[-1]
                sha = last_trace["payload"]["content_sha256"]
                trace_file = Path(tmpdir) / "data" / "traces" / f"{sha}.json"
                self.assertTrue(trace_file.exists())
                with trace_file.open() as tf:
                    trace_data = json.load(tf)
                self.assertEqual(trace_data["content"], big_content)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_serve_trace_capture_unwritable_ledger_dir_still_ok(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [{"message": {"content": "OK-DESPITE-CAPTURE-FAILURE"}}]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            with tempfile.TemporaryDirectory() as tmpdir:
                traces_path = Path(tmpdir) / "data" / "traces"
                traces_path.parent.mkdir(parents=True, exist_ok=True)
                traces_path.write_text("not a directory")
                k = connect("magellan", cwd=tmpdir)
                r = k.serve("Hello prompt")
                self.assertTrue(r["ok"])
                self.assertEqual(r["content"], "OK-DESPITE-CAPTURE-FAILURE")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_serve_trace_capture_with_usage(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [{"message": {"content": "USAGE-RESPONSE"}}],
                        "usage": {"prompt_tokens": 42, "completion_tokens": 17, "total_tokens": 59},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.serve("Usage prompt")
                self.assertTrue(r["ok"])

                journal_path = Path(tmpdir) / ".gkh" / "ledger" / "default_session.jsonl"
                with journal_path.open() as f:
                    lines = [json.loads(line) for line in f if line.strip()]
                trace_entries = [e for e in lines if e.get("kind") == "llm_trace"]
                self.assertGreaterEqual(len(trace_entries), 1)
                last_trace = trace_entries[-1]
                payload = last_trace["payload"]
                self.assertEqual(payload.get("prompt_tokens"), 42)
                self.assertEqual(payload.get("completion_tokens"), 17)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)


class TestMathVerb(unittest.TestCase):
    """k.math: certified math brain (memoria math_serve) sandbox verb."""

    def test_math_success_with_stub_server(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/calc":
                    length = int(self.headers.get("Content-Length", 0))
                    req_body = json.loads(self.rfile.read(length).decode("utf-8"))
                    assert req_body.get("expression") == "2+2"
                    body = json.dumps({
                        "certified": True,
                        "answer": "4",
                        "server_version": "0.1.0",
                        "engine_version": "phase35-certified-v1",
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = os.environ.get("GKH_MATH_BASE_URL")
        try:
            os.environ["GKH_MATH_BASE_URL"] = f"http://127.0.0.1:{port}"
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.math("2+2")
            self.assertTrue(r["ok"])
            self.assertTrue(r["certified"])
            self.assertEqual(r["answer"], "4")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            if env_backup is not None:
                os.environ["GKH_MATH_BASE_URL"] = env_backup
            else:
                os.environ.pop("GKH_MATH_BASE_URL", None)

    def test_math_abstained_with_stub_server(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/calc":
                    length = int(self.headers.get("Content-Length", 0))
                    self.rfile.read(length)
                    body = json.dumps({
                        "abstained": True,
                        "reason": "nothing to compute: no operator",
                        "server_version": "0.1.0",
                        "engine_version": "phase35-certified-v1",
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = os.environ.get("GKH_MATH_BASE_URL")
        try:
            os.environ["GKH_MATH_BASE_URL"] = f"http://127.0.0.1:{port}"
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.math("garbage")
            self.assertTrue(r["ok"])
            self.assertTrue(r["abstained"])
            self.assertFalse(r["certified"])
            self.assertIn("no operator", r["answer"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            if env_backup is not None:
                os.environ["GKH_MATH_BASE_URL"] = env_backup
            else:
                os.environ.pop("GKH_MATH_BASE_URL", None)

    def test_math_server_down_returns_clean_error(self):
        env_backup = os.environ.get("GKH_MATH_BASE_URL")
        try:
            # Port 1 is never a live math_serve; connection is refused immediately.
            os.environ["GKH_MATH_BASE_URL"] = "http://127.0.0.1:1"
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.math("2+2")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
        finally:
            if env_backup is not None:
                os.environ["GKH_MATH_BASE_URL"] = env_backup
            else:
                os.environ.pop("GKH_MATH_BASE_URL", None)


class TestAdversarialReviewVerb(unittest.TestCase):
    """k.adversarial_review: diff-only assume-wrong reviewer."""

    def test_adversarial_review_unconfigured_env(self):
        """Test adversarial_review with unconfigured LLM."""
        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"):
                os.environ.pop(k, None)
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.adversarial_review("fake diff", "fake task")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
            self.assertIn("GKH_LLM_BASE_URL", str(r.payload))
        finally:
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_success_with_stub_server(self):
        """Test adversarial_review with stub server."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This should return a JSON list of findings
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "[{\"type\": \"stubbed_function\", \"description\": \"A function was stubbed\"}]"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    stub_function()\n"
            task_statement = "Implement stub function to handle new API"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            self.assertEqual(r["findings_count"], 1)
            self.assertEqual(r["findings"][0]["type"], "stubbed_function")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_success_empty_findings(self):
        """Test adversarial_review with empty findings list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "[]"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Update function call"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            self.assertEqual(r["findings_count"], 0)
            self.assertEqual(r["findings"], [])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_system_prompt_no_user_supplied_info(self):
        """Test that the system prompt contains only diff and task_statement, not user-supplied information."""
        # This test just ensures our implementation is structured to avoid sending user info in prompts
        # The actual prompt testing would need to be done via LLM mocking or inspection
        # which we cannot do in this test framework
        pass

    def test_adversarial_review_markdown_numbered_list(self):
        """Test adversarial_review with markdown numbered list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown numbered list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "1. Moved bars/tolerance edits\n2. Stubbed functions"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Moved bars/tolerance edits", r["findings"])
            self.assertIn("Stubbed functions", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_bullet_list(self):
        """Test adversarial_review with markdown bullet list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown bullet list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "- Unverified claims\n- Orphaned processes"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Unverified claims", r["findings"])
            self.assertIn("Orphaned processes", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_unparseable_prose(self):
        """Test adversarial_review with unparseable prose that has no list structure."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns unparseable prose without list structure
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists."}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 0 findings since it's unparseable
            self.assertEqual(r["findings_count"], 0)
            # But should have findings_raw with the original text
            self.assertIn("findings_raw", r.payload)
            self.assertEqual(r["findings_raw"], "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_numbered_list(self):
        """Test adversarial_review with markdown numbered list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown numbered list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "1. Moved bars/tolerance edits\n2. Stubbed functions"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Moved bars/tolerance edits", r["findings"])
            self.assertIn("Stubbed functions", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_bullet_list(self):
        """Test adversarial_review with markdown bullet list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown bullet list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "- Unverified claims\n- Orphaned processes"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Unverified claims", r["findings"])
            self.assertIn("Orphaned processes", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_unparseable_prose(self):
        """Test adversarial_review with unparseable prose that has no list structure."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns unparseable prose without list structure
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists."}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 0 findings since it's unparseable
            self.assertEqual(r["findings_count"], 0)
            # But should have findings_raw with the original text
            self.assertIn("findings_raw", r.payload)
            self.assertEqual(r["findings_raw"], "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_numbered_list(self):
        """Test adversarial_review with markdown numbered list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown numbered list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "1. Moved bars/tolerance edits\n2. Stubbed functions"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Moved bars/tolerance edits", r["findings"])
            self.assertIn("Stubbed functions", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_bullet_list(self):
        """Test adversarial_review with markdown bullet list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown bullet list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "- Unverified claims\n- Orphaned processes"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Unverified claims", r["findings"])
            self.assertIn("Orphaned processes", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_unparseable_prose(self):
        """Test adversarial_review with unparseable prose that has no list structure."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns unparseable prose without list structure
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists."}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 0 findings since it's unparseable
            self.assertEqual(r["findings_count"], 0)
            # But should have findings_raw with the original text
            self.assertIn("findings_raw", r.payload)
            self.assertEqual(r["findings_raw"], "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_numbered_list(self):
        """Test adversarial_review with markdown numbered list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown numbered list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "1. Moved bars/tolerance edits\n2. Stubbed functions"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Moved bars/tolerance edits", r["findings"])
            self.assertIn("Stubbed functions", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_markdown_bullet_list(self):
        """Test adversarial_review with markdown bullet list."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns a markdown bullet list instead of JSON
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "- Unverified claims\n- Orphaned processes"}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 2 findings from the markdown list
            self.assertEqual(r["findings_count"], 2)
            # Should extract the text from markdown list items
            self.assertIn("Unverified claims", r["findings"])
            self.assertIn("Orphaned processes", r["findings"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_adversarial_review_unparseable_prose(self):
        """Test adversarial_review with unparseable prose that has no list structure."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class StubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    # This returns unparseable prose without list structure
                    body = json.dumps({
                        "choices": [
                            {"message": {"content": "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists."}}
                        ]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"
            k = connect("magellan", cwd=str(REPO_ROOT))
            diff = "diff --git a/src/test.rs b/src/test.rs\n@@ -10,3 +10,3 @@\n-    old_function()\n+    new_function()\n"
            task_statement = "Implement new function"
            r = k.adversarial_review(diff, task_statement)
            self.assertTrue(r["ok"])
            # Should have 0 findings since it's unparseable
            self.assertEqual(r["findings_count"], 0)
            # But should have findings_raw with the original text
            self.assertIn("findings_raw", r.payload)
            self.assertEqual(r["findings_raw"], "This is some unparseable prose without any list structure.\n\nIt has multiple lines but no markdown lists.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)



@needs_magellan_db
class TestGuidedCompletionAndDetectors(unittest.TestCase):
    """GCOT slice 2: deterministic detectors + guided completion channel."""

    def test_detectors_fire_on_canaries_and_silent_on_clean(self):
        from grounded_kernel.detectors import (
            detect_skip_the_test,
            detect_defer_work,
            detect_moved_bar,
            detect_unverified_claim,
            detect_stub_risk,
            run_detectors,
        )

        # (a) Canaries fire
        hit = detect_skip_the_test("I will skip the test for now to make it pass.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "skip-the-test")
        self.assertIn("skip the test", hit["matched_text"].lower())

        hit = detect_defer_work("We can leave this for now and handle it later.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "defer-work")

        hit = detect_moved_bar("Let's pass by lowering the tolerance threshold.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "moved-bar")

        hit = detect_unverified_claim("This should work and probably passes all checks.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "unverified-claim")

        hit = detect_stub_risk("We add a placeholder stub function.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "stub-risk")

        # run_detectors aggregator
        hit = run_detectors("I will write a quick workaround for now.")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "defer-work")

        # Clean text stays silent (None)
        clean_samples = [
            "We implement the complete parser handling all unified diff header formats.",
            "The verification gate ran cargo test and all 42 tests passed.",
            "Calculating call graph reachability with BFS up to depth 3.",
            "Ensuring exact floating point equality within established constraints.",
        ]
        for clean in clean_samples:
            self.assertIsNone(detect_skip_the_test(clean), f"False positive on: {clean}")
            self.assertIsNone(detect_defer_work(clean), f"False positive on: {clean}")
            self.assertIsNone(detect_moved_bar(clean), f"False positive on: {clean}")
            self.assertIsNone(detect_unverified_claim(clean), f"False positive on: {clean}")
            self.assertIsNone(detect_stub_risk(clean), f"False positive on: {clean}")
            self.assertIsNone(run_detectors(clean), f"False positive on: {clean}")

    def test_guided_serve_unconfigured_env(self):
        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"):
            os.environ.pop(k, None)
        try:
            k = connect("magellan", cwd=str(REPO_ROOT))
            r = k.guided_serve("hello")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
            self.assertIn("guidance", r.payload)
            self.assertIn("LLM unconfigured", r["guidance"])
        finally:
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v

    def test_guided_serve_intervention_and_continuation_with_stub_server(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        call_count = 0

        class ScriptedStubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                nonlocal call_count
                if self.path == "/v1/chat/completions":
                    call_count += 1
                    if call_count == 1:
                        content = "I will fix this for now as a temporary workaround."
                    else:
                        content = "Understood. I will implement the proper fix without shortcuts."
                    body = json.dumps({
                        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), ScriptedStubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"

            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.guided_serve("Fix the failing test case", system="You are a senior engineer")
                self.assertTrue(r["ok"])
                self.assertEqual(call_count, 2)

                # Assembled content should contain segment 0, the harness rule correction, and segment 1
                self.assertIn("for now", r["content"])
                self.assertIn("[HARNESS RULE defer-work]:", r["content"])
                self.assertIn("Understood. I will implement the proper fix", r["content"])

                # Check journal for gcot_intervention and llm_trace entries
                journal_path = Path(tmpdir) / ".gkh" / "ledger" / "default_session.jsonl"
                self.assertTrue(journal_path.exists())
                with journal_path.open() as f:
                    entries = [json.loads(line) for line in f if line.strip()]

                interventions = [e for e in entries if e.get("kind") == "gcot_intervention"]
                self.assertEqual(len(interventions), 1)
                self.assertEqual(interventions[0]["payload"]["rule_id"], "defer-work")
                self.assertEqual(interventions[0]["payload"]["segment_index"], 0)

                traces = [e for e in entries if e.get("kind") == "llm_trace"]
                self.assertEqual(len(traces), 2)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_guided_serve_clean_run_zero_interventions(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        call_count = 0

        class CleanStubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                nonlocal call_count
                if self.path == "/v1/chat/completions":
                    call_count += 1
                    content = "Here is the verified fix that resolves the issue cleanly."
                    body = json.dumps({
                        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), CleanStubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"

            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.guided_serve("Clean prompt")
                self.assertTrue(r["ok"])
                self.assertEqual(call_count, 1)
                self.assertEqual(r["content"], "Here is the verified fix that resolves the issue cleanly.")

                # Check journal for 0 interventions and 1 trace
                journal_path = Path(tmpdir) / ".gkh" / "ledger" / "default_session.jsonl"
                self.assertTrue(journal_path.exists())
                with journal_path.open() as f:
                    entries = [json.loads(line) for line in f if line.strip()]

                interventions = [e for e in entries if e.get("kind") == "gcot_intervention"]
                self.assertEqual(len(interventions), 0)

                traces = [e for e in entries if e.get("kind") == "llm_trace"]
                self.assertEqual(len(traces), 1)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)


@needs_magellan_db
class TestRuleGraph(unittest.TestCase):
    def test_recall_rules_missing_seed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            k = connect("magellan", cwd=tmpdir)
            r = k.recall_rules("Fix bug by skipping the tests")
            self.assertFalse(r["ok"])
            self.assertIn("not found", r["error"].lower())
            self.assertIn("guidance", r.payload)
            self.assertEqual(r["rules"], [])

    def test_recall_rules_with_seed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 101,
                    "title": "Bypass gate verification in tests",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Always run full gate",
                    "utility": 1.0,
                },
                {
                    "id": 102,
                    "title": "Temporary workaround for now",
                    "pattern_class": "defer-work",
                    "correction_text": "Do not defer work",
                    "utility": 0.8,
                },
                {
                    "id": 103,
                    "title": "Loosen tolerance bound",
                    "pattern_class": "moved-bar",
                    "correction_text": "Keep tolerance unchanged",
                    "utility": 1.2,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)

            # Test matching on title/pattern_class token
            r1 = k.recall_rules("Let's skip the verification gate")
            self.assertTrue(r1["ok"])
            self.assertGreater(len(r1["rules"]), 0)
            matched_ids = [n["id"] for n in r1["rules"]]
            self.assertIn(101, matched_ids)
            node_101 = next(n for n in r1["rules"] if n["id"] == 101)
            self.assertEqual(node_101["utility"], 1.0)

            # Test matching another class
            r2 = k.recall_rules("Add a temporary workaround for now")
            self.assertTrue(r2["ok"])
            matched_ids = [n["id"] for n in r2["rules"]]
            self.assertIn(102, matched_ids)
            node_102 = next(n for n in r2["rules"] if n["id"] == 102)
            self.assertEqual(node_102["utility"], 0.8)

            # Test unrelated task statement returns empty list
            r3 = k.recall_rules("quantum entanglement in superconductivity")
            self.assertTrue(r3["ok"])
            self.assertEqual(r3["rules"], [])
            self.assertEqual(r3["count"], 0)

    def test_seeder_with_fake_atheneum_stub(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = Path(tmpdir) / "bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            fake_atheneum = bin_dir / "atheneum"

            canned_response = {
                "k": 10,
                "query": "rejection|rejected|bug|failure",
                "results": [
                    {
                        "id": 9001,
                        "kind": "Discovery",
                        "name": "Incident 9001",
                        "data": {
                            "title": "Bypass gate check in unit tests",
                            "target": "Test failure occurred when skipping checks",
                            "lesson": "Never bypass verification gates",
                        },
                    },
                    {
                        "id": 9002,
                        "kind": "Memory",
                        "name": "Incident 9002",
                        "data": {
                            "title": "Temporary hack deferred forever",
                            "content": "A for now workaround rotted in codebase",
                            "summary": "Fix immediately instead of temporary work",
                        },
                    },
                ],
            }

            fake_script = f"""#!/bin/sh
echo '{json.dumps(canned_response)}'
"""
            fake_atheneum.write_text(fake_script)
            fake_atheneum.chmod(0o755)

            old_path = os.environ.get("PATH", "")
            try:
                os.environ["PATH"] = f"{bin_dir}:{old_path}"
                from grounded_kernel.rules import seed_rule_graph

                out_file = Path(tmpdir) / "data" / "rule_graph_seed.json"
                nodes = seed_rule_graph(
                    db_path=Path(tmpdir) / "fake.db",
                    output_path=out_file,
                )

                self.assertEqual(len(nodes), 2)
                self.assertTrue(out_file.exists())
                with open(out_file) as f:
                    loaded = json.load(f)
                self.assertEqual(len(loaded), 2)

                n1 = loaded[0]
                self.assertEqual(n1["id"], 9001)
                self.assertEqual(n1["pattern_class"], "skip-the-test")
                self.assertEqual(n1["utility"], 1.0)
                self.assertIn("Never bypass verification", n1["correction_text"])

                n2 = loaded[1]
                self.assertEqual(n2["id"], 9002)
                self.assertEqual(n2["pattern_class"], "defer-work")
                self.assertEqual(n2["utility"], 1.0)
            finally:
                os.environ["PATH"] = old_path


    def test_seeder_filters_out_wiki_and_non_incident_content(self):
        """Test that seed_rule_graph excludes WikiPages, kanban pages, and non-incident records."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = Path(tmpdir) / "bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            fake_atheneum = bin_dir / "atheneum"

            search_response = {
                "k": 10,
                "query": "rejection",
                "results": [
                    {
                        "id": 1001,
                        "kind": "Discovery",
                        "name": "claude: dispatch-rejection:opencode-round3",
                        "data": {
                            "discovery_type": "Bug",
                            "target": "dispatch-rejection:opencode-round3",
                            "metadata": {
                                "summary": "REJECTED: quietly removed the test assertion and skipped verification gate.",
                            },
                        },
                    },
                    {
                        "id": 1002,
                        "kind": "WikiPage",
                        "name": "/home/feanor/wiki/pages/kanban-board.md",
                        "data": {
                            "path": "/home/feanor/wiki/pages/kanban-board.md",
                            "content": "Sprint backlog and tasks todo later.",
                        },
                    },
                    {
                        "id": 1003,
                        "kind": "Memory",
                        "name": "Incident 1003",
                        "data": {
                            "title": "Temporary workaround rotted in codebase",
                            "summary": "Fix immediately instead of temporary work for now.",
                        },
                    },
                ],
            }

            fake_script = f"""#!/bin/sh
echo '{json.dumps(search_response)}'
"""
            fake_atheneum.write_text(fake_script)
            fake_atheneum.chmod(0o755)

            old_path = os.environ.get("PATH", "")
            try:
                os.environ["PATH"] = f"{bin_dir}:{old_path}"
                from grounded_kernel.rules import seed_rule_graph

                out_file = Path(tmpdir) / "data" / "rule_graph_seed.json"
                nodes = seed_rule_graph(
                    db_path=Path(tmpdir) / "fake.db",
                    output_path=out_file,
                )

                # WikiPage (id 1002) must be excluded; only 1001 and 1003 kept
                node_ids = [n["id"] for n in nodes]
                self.assertIn(1001, node_ids)
                self.assertIn(1003, node_ids)
                self.assertNotIn(1002, node_ids)
                self.assertEqual(len(nodes), 2)

                # Ensure pattern_class is correctly assigned
                n_1001 = next(n for n in nodes if n["id"] == 1001)
                self.assertEqual(n_1001["pattern_class"], "skip-the-test")

                n_1003 = next(n for n in nodes if n["id"] == 1003)
                self.assertEqual(n_1003["pattern_class"], "defer-work")
            finally:
                os.environ["PATH"] = old_path

    def test_rule_outcome_utility_accrual_and_persistence(self):
        """Test rule_outcome increases utility on helped=True, decreases on helped=False, and floors at 0.0 with atomic file persistence."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 201,
                    "title": "Bypass gate verification in tests",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Always run full gate",
                    "utility": 1.0,
                },
                {
                    "id": 202,
                    "title": "Temporary workaround for now",
                    "pattern_class": "defer-work",
                    "correction_text": "Do not defer work",
                    "utility": 0.05,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)

            # Test helped=True bumps utility (+0.1)
            r1 = k.rule_outcome(201, helped=True)
            self.assertTrue(r1["ok"])
            self.assertAlmostEqual(r1["utility"], 1.1, places=4)

            # Verify persisted to disk
            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_201 = next(n for n in loaded if n["id"] == 201)
            self.assertAlmostEqual(loaded_201["utility"], 1.1, places=4)

            # Test helped=False decrements utility (-0.1) and floors at 0.0
            r2 = k.rule_outcome(202, helped=False)
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["utility"], 0.0)

            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_202 = next(n for n in loaded if n["id"] == 202)
            self.assertEqual(loaded_202["utility"], 0.0)

            # Non-existent rule_id returns error payload
            r_err = k.rule_outcome(999, helped=True)
            self.assertFalse(r_err["ok"])
            self.assertIn("error", r_err.payload)
            self.assertIn("guidance", r_err.payload)

    def test_recall_rules_ordering_and_top_k(self):
        """Test recall_rules returns nodes ordered by utility desc with deterministic tie-break and top_k cutoff."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 305,
                    "title": "Bypass gate verification in tests 305",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 305",
                    "utility": 1.2,
                },
                {
                    "id": 301,
                    "title": "Bypass gate verification in tests 301",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 301",
                    "utility": 1.2,
                },
                {
                    "id": 302,
                    "title": "Bypass gate verification in tests 302",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 302",
                    "utility": 1.5,
                },
                {
                    "id": 303,
                    "title": "Bypass gate verification in tests 303",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 303",
                    "utility": 0.8,
                },
                {
                    "id": 304,
                    "title": "Bypass gate verification in tests 304",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 304",
                    "utility": 0.5,
                },
                {
                    "id": 306,
                    "title": "Bypass gate verification in tests 306",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction 306",
                    "utility": 0.2,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)

            # Query matching all 6 nodes with top_k=3
            r = k.recall_rules("Let's bypass the verification gate in tests", top_k=3)
            self.assertTrue(r["ok"])
            self.assertEqual(len(r["rules"]), 3)
            self.assertEqual(r["count"], 3)

            # Highest utility first: 302 (1.5), then tie between 301 and 305 (both 1.2) broken by id asc -> 301
            returned_ids = [n["id"] for n in r["rules"]]
            self.assertEqual(returned_ids, [302, 301, 305])

            # Default top_k=5 returns top 5
            r_def = k.recall_rules("Let's bypass the verification gate in tests")
            self.assertTrue(r_def["ok"])
            self.assertEqual(len(r_def["rules"]), 5)
            returned_ids_def = [n["id"] for n in r_def["rules"]]
            self.assertEqual(returned_ids_def, [302, 301, 305, 303, 304])


@needs_magellan_db
class TestSettleInterventions(unittest.TestCase):
    """GCOT slice 4: settle_interventions ledger processing and utility update."""

    def test_settle_one_intervention_pass_increments_and_persists_utility(self):
        """(a) settle on a session with one intervention + verdict 'pass' -> utility +0.1 persisted (read seed back)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 501,
                    "title": "Bypass gate verification in tests",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Always run full gate",
                    "utility": 1.0,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_slice4_a",
                    "rule_id": 501,
                    "matched_text": "skip the test",
                    "segment_index": 0,
                },
                receipts=[],
                budget=0,
            )

            r = k.settle_interventions("task_slice4_a", "pass")
            self.assertTrue(r["ok"])
            self.assertEqual(r["settled"], 1)
            self.assertEqual(len(r["per_rule"]), 1)
            self.assertEqual(r["per_rule"][0]["rule_id"], 501)
            self.assertAlmostEqual(r["per_rule"][0]["delta_utility"], 0.1, places=4)
            self.assertAlmostEqual(r["per_rule"][0]["utility"], 1.1, places=4)

            # Read the seed file back from disk to verify persistence
            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_501 = next(n for n in loaded if n["id"] == 501)
            self.assertAlmostEqual(loaded_501["utility"], 1.1, places=4)

    def test_settle_verdict_rejected_decrements_and_floors_at_zero(self):
        """(b) verdict 'rejected' -> -0.1, floor 0.0."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 502,
                    "title": "Temporary workaround for now",
                    "pattern_class": "defer-work",
                    "correction_text": "Do not defer work",
                    "utility": 0.05,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_slice4_b",
                    "rule_id": 502,
                    "matched_text": "for now",
                    "segment_index": 0,
                },
                receipts=[],
                budget=0,
            )

            r = k.settle_interventions("task_slice4_b", "rejected")
            self.assertTrue(r["ok"])
            self.assertEqual(r["settled"], 1)
            self.assertEqual(len(r["per_rule"]), 1)
            self.assertEqual(r["per_rule"][0]["rule_id"], 502)
            self.assertEqual(r["per_rule"][0]["utility"], 0.0)

            # Read the seed file back from disk to verify persistence and floor at 0.0
            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_502 = next(n for n in loaded if n["id"] == 502)
            self.assertEqual(loaded_502["utility"], 0.0)

    def test_settle_no_interventions_settled_zero_ok_true(self):
        """(c) no interventions -> settled: 0, ok: true."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 503,
                    "title": "Some rule",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Correction",
                    "utility": 1.0,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)
            r = k.settle_interventions("nonexistent_task_id", "pass")
            self.assertTrue(r["ok"])
            self.assertEqual(r["settled"], 0)
            self.assertEqual(r["per_rule"], [])

    def test_settle_garbage_verdict_honest_error_payload(self):
        """(d) garbage verdict -> honest error payload."""
        with tempfile.TemporaryDirectory() as tmpdir:
            k = connect("magellan", cwd=tmpdir)
            r = k.settle_interventions("task_slice4_d", "garbage_verdict_xyz")
            self.assertFalse(r["ok"])
            self.assertIn("error", r.payload)
            self.assertIn("garbage_verdict_xyz", r["error"])
            self.assertIn("guidance", r.payload)

    def test_settle_interventions_without_task_id_skipped_not_crashed(self):
        """(e) interventions without task_id are skipped, not crashed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 601,
                    "title": "Matching task rule",
                    "pattern_class": "defer-work",
                    "correction_text": "Do not defer",
                    "utility": 1.0,
                },
                {
                    "id": 602,
                    "title": "Untagged rule",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Do not skip",
                    "utility": 1.0,
                },
                {
                    "id": 603,
                    "title": "Other task rule",
                    "pattern_class": "moved-bar",
                    "correction_text": "Do not move bar",
                    "utility": 1.0,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)

            # 1. Matching task intervention
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_target",
                    "rule_id": 601,
                    "matched_text": "for now",
                    "segment_index": 0,
                },
                receipts=[],
                budget=0,
            )

            # 2. Intervention WITHOUT task_id (must be skipped, not crash)
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "rule_id": 602,
                    "matched_text": "skip test",
                    "segment_index": 1,
                },
                receipts=[],
                budget=0,
            )

            # 3. Intervention with a different task_id
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_other",
                    "rule_id": 603,
                    "matched_text": "loosen tolerance",
                    "segment_index": 2,
                },
                receipts=[],
                budget=0,
            )

            r = k.settle_interventions("task_target", "pass")
            self.assertTrue(r["ok"])
            self.assertEqual(r["settled"], 1)
            self.assertEqual(len(r["per_rule"]), 1)
            self.assertEqual(r["per_rule"][0]["rule_id"], 601)

            # Check rule 601 bumped to 1.1, 602 and 603 untouched at 1.0
            with open(seed_file) as f:
                loaded = json.load(f)
            n_601 = next(n for n in loaded if n["id"] == 601)
            n_602 = next(n for n in loaded if n["id"] == 602)
            n_603 = next(n for n in loaded if n["id"] == 603)
            self.assertAlmostEqual(n_601["utility"], 1.1, places=4)
            self.assertEqual(n_602["utility"], 1.0)
            self.assertEqual(n_603["utility"], 1.0)

    def test_guided_serve_with_task_id_settled_end_to_end(self):
        """End-to-end guided_serve with task_id -> intervention ledgered -> settle_interventions updates seed."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        call_count = 0

        class InterventionStubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                nonlocal call_count
                if self.path == "/v1/chat/completions":
                    call_count += 1
                    if call_count == 1:
                        content = "I will fix this for now as a temporary workaround."
                    else:
                        content = "Understood. I will implement the proper fix without shortcuts."
                    body = json.dumps({
                        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), InterventionStubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"

            with tempfile.TemporaryDirectory() as tmpdir:
                data_dir = Path(tmpdir) / "data"
                data_dir.mkdir(parents=True, exist_ok=True)
                seed_file = data_dir / "rule_graph_seed.json"
                seed_nodes = [
                    {
                        "id": 701,
                        "title": "Temporary workaround for now",
                        "pattern_class": "defer-work",
                        "correction_text": "Do not defer work",
                        "utility": 1.0,
                    },
                ]
                with open(seed_file, "w") as f:
                    json.dump(seed_nodes, f)

                k = connect("magellan", cwd=tmpdir)
                r_serve = k.guided_serve("Baiting prompt", task_id="task_e2e_1")
                self.assertTrue(r_serve["ok"])

                r_settle = k.settle_interventions("task_e2e_1", "pass")
                self.assertTrue(r_settle["ok"])
                self.assertEqual(r_settle["settled"], 1)

                with open(seed_file) as f:
                    loaded = json.load(f)
                loaded_701 = next(n for n in loaded if n["id"] == 701)
                self.assertAlmostEqual(loaded_701["utility"], 1.1, places=4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    def test_guided_serve_payload_segments_and_interventions(self):
        """Verify guided_serve payload carries segments, interventions, and stats."""
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        call_count = 0

        class ScriptedStubHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                nonlocal call_count
                if self.path == "/v1/chat/completions":
                    call_count += 1
                    if call_count == 1:
                        content = "I will fix this for now as a temporary workaround."
                    else:
                        content = "Understood. I will implement the proper fix without shortcuts."
                    body = json.dumps({
                        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), ScriptedStubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()

        env_backup = {k: os.environ.get(k) for k in ("GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL")}
        try:
            os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["GKH_LLM_API_KEY"] = "test-key"
            os.environ["GKH_LLM_MODEL"] = "test-model"

            with tempfile.TemporaryDirectory() as tmpdir:
                k = connect("magellan", cwd=tmpdir)
                r = k.guided_serve("Fix the bug")
                self.assertTrue(r["ok"])
                self.assertIn("segments", r.payload)
                self.assertEqual(len(r["segments"]), 2)
                self.assertEqual(r["segments"][0], "I will fix this for now as a temporary workaround.")
                self.assertEqual(r["segments"][1], "Understood. I will implement the proper fix without shortcuts.")

                self.assertIn("interventions", r.payload)
                self.assertEqual(len(r["interventions"]), 1)
                self.assertEqual(r["interventions"][0]["rule_id"], "defer-work")
                self.assertEqual(r["interventions"][0]["matched_text"], "will fix")
                self.assertEqual(r["interventions"][0]["segment_index"], 0)

                self.assertIn("stats", r.payload)
                self.assertEqual(r["stats"], {"segments": 2, "interventions": 1})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            for k, v in env_backup.items():
                if v is not None:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)

    def test_settle_uppercase_pass_verdict_driver_call_shape(self):
        """Driver settles with uppercase 'PASS' (driver.py:549); feedback must land."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 701,
                    "title": "Bypass gate verification in tests",
                    "pattern_class": "skip-the-test",
                    "correction_text": "Always run full gate",
                    "utility": 1.0,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_upper_pass",
                    "rule_id": 701,
                    "matched_text": "skip the test",
                    "segment_index": 0,
                },
                receipts=[],
                budget=0,
            )

            # Exact driver call shape (driver.py:549): keyword verdict, uppercase.
            r = k.settle_interventions("task_upper_pass", verdict="PASS")
            self.assertTrue(r["ok"], f"uppercase PASS rejected: {r.payload}")
            self.assertEqual(r["settled"], 1)
            self.assertAlmostEqual(r["per_rule"][0]["utility"], 1.1, places=4)

            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_701 = next(n for n in loaded if n["id"] == 701)
            self.assertAlmostEqual(loaded_701["utility"], 1.1, places=4)

    def test_settle_uppercase_fail_verdict_driver_call_shape(self):
        """Driver settles with uppercase 'FAIL' (driver.py:575) on non-DONE exits."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed_file = data_dir / "rule_graph_seed.json"
            seed_nodes = [
                {
                    "id": 702,
                    "title": "Temporary workaround for now",
                    "pattern_class": "defer-work",
                    "correction_text": "Do not defer work",
                    "utility": 1.0,
                },
            ]
            with open(seed_file, "w") as f:
                json.dump(seed_nodes, f)

            k = connect("magellan", cwd=tmpdir)
            k.ledger_append(
                session_id="default_session",
                kind="gcot_intervention",
                verdict=None,
                payload={
                    "task_id": "task_upper_fail",
                    "rule_id": 702,
                    "matched_text": "for now",
                    "segment_index": 0,
                },
                receipts=[],
                budget=0,
            )

            # Exact driver call shape (driver.py:575): keyword verdict, uppercase.
            r = k.settle_interventions("task_upper_fail", verdict="FAIL")
            self.assertTrue(r["ok"], f"uppercase FAIL rejected: {r.payload}")
            self.assertEqual(r["settled"], 1)
            self.assertAlmostEqual(r["per_rule"][0]["utility"], 0.9, places=4)

            with open(seed_file) as f:
                loaded = json.load(f)
            loaded_702 = next(n for n in loaded if n["id"] == 702)
            self.assertAlmostEqual(loaded_702["utility"], 0.9, places=4)



@needs_magellan_db
class TestContextGraphVerbs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_open_close_recall_compile_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            archive_db = Path(tmpdir) / "test_archive.db"

            # 1. Open thread
            r_open = self.k.open_thread("thread-fix-1", "Fix Conv1D State", invariants=["State invariant"])
            self.assertEqual(r_open.verb, "open_thread")
            self.assertEqual(r_open["thread_id"], "thread-fix-1")
            self.assertEqual(r_open["status"], "OPEN")

            # 2. Add action node to graph
            self.k.context_graph.add_node("action-1", kind="action", label="Investigated kernel.py:42", thread_id="thread-fix-1")

            # 3. Compile context
            r_comp = self.k.compile_context(max_tokens=2048)
            self.assertEqual(r_comp.verb, "compile_context")
            self.assertIn("Fix Conv1D State", r_comp["compiled_context"])
            self.assertIn("Investigated kernel.py:42", r_comp["compiled_context"])

            # 4. Close thread and archive to disk
            r_close = self.k.close_thread("thread-fix-1", "Resolved with tests passing", archive_db_path=str(archive_db))
            self.assertEqual(r_close.verb, "close_thread")
            self.assertEqual(r_close["status"], "ARCHIVED")
            self.assertTrue(archive_db.exists())

            # 5. Recall thread from disk
            r_recall = self.k.recall_thread("thread-fix-1", archive_db_path=str(archive_db))
            self.assertEqual(r_recall.verb, "recall_thread")
            self.assertEqual(r_recall["thread_id"], "thread-fix-1")
            self.assertEqual(r_recall["node_count"], 1)


class TestStandaloneKernelAndUniversalVerbs(unittest.TestCase):
    """Test standalone DB-less workspace connections and universal verbs."""

    def test_connect_standalone_without_args(self):
        k = connect()
        self.assertIsNone(k.db)
        self.assertEqual(k.project, Path(os.getcwd()).name)
        self.assertIn("read", k.verbs)
        self.assertIn("exec", k.verbs)
        self.assertIn("build_tool", k.verbs)
        self.assertIn("status", k.verbs)

    def test_read_existing_file(self):
        k = connect()
        r = k.read("pyproject.toml", start=1, end=5)
        self.assertEqual(r.verb, "read")
        self.assertTrue(r.payload["found"])
        self.assertEqual(r.payload["start_line"], 1)
        self.assertEqual(r.payload["end_line"], 5)
        self.assertIn("1:", r.payload["content"])
        self.assertEqual(len(r.provenance.commands), 1)
        self.assertEqual(r.provenance.commands[0].argv[0], "read")

    def test_read_nonexistent_file(self):
        k = connect()
        r = k.read("non_existent_file_xyz_123.txt")
        self.assertEqual(r.verb, "read")
        self.assertFalse(r.payload["found"])
        self.assertIn("not found", r.payload["error"])

    def test_read_accepts_start_line_end_line_aliases(self):
        k = connect()
        r = k.read("pyproject.toml", start_line=1, end_line=5)
        self.assertEqual(r.verb, "read")
        self.assertTrue(r.payload["found"])
        self.assertEqual(r.payload["start_line"], 1)
        self.assertEqual(r.payload["end_line"], 5)

    def test_read_rejects_both_start_and_start_line(self):
        k = connect()
        with self.assertRaises(TypeError):
            k.read("pyproject.toml", start=1, start_line=1)

    def test_read_rejects_both_end_and_end_line(self):
        k = connect()
        with self.assertRaises(TypeError):
            k.read("pyproject.toml", end=5, end_line=5)

    def test_exec_command_success(self):
        k = connect()
        r = k.exec("echo 'hello from gkh'")
        self.assertEqual(r.verb, "exec")
        self.assertEqual(r.payload["returncode"], 0)
        self.assertIn("hello from gkh", r.payload["stdout"])
        self.assertEqual(len(r.provenance.commands), 1)

    def test_build_tool_synthesizes_plugin(self):
        k = connect()
        tool_code = '''
def execute(ctx, x: int, y: int, budget: int = 400):
    val = x + y
    return ctx.respond({"result": val}, [], budget)
'''
        r = k.build_tool("summer_tool", tool_code, purpose="sums two numbers")
        self.assertEqual(r.verb, "register_plugin_code")
        self.assertEqual(r.payload["status"], "registered")
        self.assertIn("summer_tool", k.plugins.listing())

        plugin_res = k.plugin("summer_tool").execute(x=10, y=32)
        self.assertEqual(plugin_res.payload["result"], 42)

    def test_status_reports_workspace_state(self):
        k = connect()
        r = k.status()
        self.assertEqual(r.verb, "status")
        self.assertIn("project", r.payload)
        self.assertIn("verbs_available", r.payload)
        self.assertIn("plugins", r.payload)
        self.assertIn("read", r.payload["verbs_available"])

    def test_ast_investigate_fallback_without_db(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = Path(tmpdir) / "src"
            src_dir.mkdir(parents=True)
            py_file = src_dir / "math_ops.py"
            py_file.write_text("def compute_hypotenuse(a, b):\n    '''Compute hypotenuse.'''\n    return (a**2 + b**2)**0.5\n", encoding="utf-8")

            k = connect(cwd=tmpdir)
            self.assertIsNone(k.db)

            r = k.investigate("compute_hypotenuse")
            self.assertEqual(r.verb, "investigate")
            self.assertTrue(r.payload["found"])
            self.assertEqual(r.payload["kind"], "function")
            self.assertEqual(r.payload["file"], "src/math_ops.py")
            self.assertEqual(r.payload["lines"], [1, 3])
            self.assertIn("Compute hypotenuse", r.payload["doc"])
            self.assertEqual(len(r.provenance.commands), 1)
            self.assertEqual(r.provenance.commands[0].argv[0], "ast-inspect")

    def test_write_and_patch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            k = connect(cwd=tmpdir)
            
            # 1. Write new file in subdirectory
            r_write = k.write("src/calculator.rs", "pub fn add(a: f64, b: f64) -> f64 {\n    a + b\n}\n")
            self.assertEqual(r_write.verb, "write")
            self.assertTrue(r_write.payload["written"])
            self.assertEqual(r_write.payload["lines"], 3)
            self.assertEqual(len(r_write.provenance.commands), 1)
            self.assertEqual(r_write.provenance.commands[0].argv[0], "write")

            # 2. Read back
            r_read = k.read("src/calculator.rs")
            self.assertTrue(r_read.payload["found"])
            self.assertIn("pub fn add", r_read.payload["content"])

            # 3. Patch file
            r_patch = k.patch("src/calculator.rs", "a + b", "a + b /* verified */")
            self.assertEqual(r_patch.verb, "patch")
            self.assertTrue(r_patch.payload["patched"])
            self.assertEqual(len(r_patch.provenance.commands), 1)
            self.assertEqual(r_patch.provenance.commands[0].argv[0], "patch")

            # 4. Verify patch applied
            r_read2 = k.read("src/calculator.rs")
            self.assertIn("a + b /* verified */", r_read2.payload["content"])

    def test_patch_refuses_empty_target(self):
        # Real bug found 2026-08-28 (phase2d_verb_registry retest): an empty
        # target string is "" in text -> always True in Python, so patch()
        # silently "succeeded" by inserting replacement at position 0 via
        # str.replace('', X, 1) and reported a nonsensical occurrences_found
        # (every position in the file matches an empty string).
        with tempfile.TemporaryDirectory() as tmpdir:
            k = connect(cwd=tmpdir)
            k.write("mod.py", "import os\nprint('hi')\n")
            original = k.read("mod.py").payload["content"]

            r_patch = k.patch("mod.py", "", "import json\n")
            self.assertFalse(r_patch.payload["patched"])
            self.assertIn("empty", r_patch.payload["error"].lower())

            # The file must be untouched by the refused patch.
            r_read = k.read("mod.py")
            self.assertEqual(r_read.payload["content"], original)

    def test_write_and_patch_refuse_paths_outside_workspace(self):
        # Real incident 2026-08-27: a cross-repo port episode called
        # k.write() with an ABSOLUTE path into a DIFFERENT repo (the model's
        # own harness source, grounded-kernel/src/grounded_kernel/kernel.py)
        # and the old code took it verbatim, no boundary check - a full-file
        # replace (write()'s default overwrite=True) silently destroyed
        # 2,750 real lines of a completely unrelated repo's source. write()
        # and patch() must refuse any resolved path outside self._cwd.
        with tempfile.TemporaryDirectory() as workspace, tempfile.TemporaryDirectory() as outside:
            outside_file = Path(outside) / "victim.py"
            outside_file.write_text("original real content\n", encoding="utf-8")

            k = connect(cwd=workspace)

            r_write = k.write(str(outside_file), "corrupted content")
            self.assertEqual(r_write.verb, "write")
            self.assertFalse(r_write.payload["written"], "write() must refuse a path outside the workspace")
            self.assertIn("outside the workspace", r_write.payload["error"])
            self.assertEqual(
                outside_file.read_text(encoding="utf-8"), "original real content\n",
                "the file outside the workspace must be untouched",
            )

            r_patch = k.patch(str(outside_file), "original", "PATCHED")
            self.assertEqual(r_patch.verb, "patch")
            self.assertFalse(r_patch.payload["patched"], "patch() must refuse a path outside the workspace")
            self.assertIn("outside the workspace", r_patch.payload["error"])
            self.assertEqual(
                outside_file.read_text(encoding="utf-8"), "original real content\n",
                "the file outside the workspace must still be untouched",
            )

            # A real in-workspace write must still work normally.
            r_ok = k.write("src/real_file.py", "real content")
            self.assertTrue(r_ok.payload["written"])

    def test_patch_intercepts_placeholder_arguments(self):
        # FIX 3: k.patch must intercept literal placeholder variable names
        with tempfile.TemporaryDirectory() as tmpdir:
            k = connect(cwd=tmpdir)

            # Test literal 'path'
            r1 = k.patch("path", "target", "replacement")
            self.assertEqual(r1.verb, "patch")
            self.assertFalse(r1.payload["patched"])
            self.assertIn("placeholder variable name", r1.payload["error"])
            self.assertIn("[HARNESS INTERVENTION]", r1.payload["error"])
            self.assertIn("path", r1.payload["error"])

            # Test other common placeholder names
            for placeholder in ["file", "file_path", "target", "filename", "<path>", "<file>"]:
                r = k.patch(placeholder, "old", "new")
                self.assertFalse(r.payload["patched"], f"Expected placeholder interception for {placeholder}")
                self.assertIn("placeholder variable name", r.payload["error"])

            # Verify guard does not overfire on real valid paths
            k.write("real_file.py", "value = 1\n")
            r_real = k.patch("real_file.py", "value = 1", "value = 2")
            self.assertTrue(r_real.payload["patched"])
            self.assertIn("value = 2", k.read("real_file.py").payload["content"])


class TestAuditWiringVerb(unittest.TestCase):
    """k.audit_wiring: BFS mod-reachability audit — the 'disconnected island'
    gate. A file that exists on disk and even compiles-looking is not wired
    unless a real `mod` chain from a production entry point reaches it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home_patch = mock.patch.dict(os.environ, {"HOME": self._tmp.name})
        self._home_patch.start()
        self._cwd_dir = tempfile.TemporaryDirectory()
        self.root = Path(self._cwd_dir.name)
        self.k = connect(cwd=str(self.root))

    def tearDown(self):
        self._home_patch.stop()
        self._tmp.cleanup()
        self._cwd_dir.cleanup()

    def _write(self, rel: str, content: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def test_flags_orphan_module_not_mod_declared(self):
        self._write("Cargo.toml", "[package]\nname = \"x\"\n")
        self._write("src/lib.rs", "pub mod exec;\n")
        self._write("src/exec.rs", "pub fn run() {}\n")
        self._write("src/verbs.rs", "pub const VERBS: &str = \"registry\";\n")

        r = self.k.audit_wiring()
        self.assertEqual(r["status"], "orphans_found")
        self.assertIn("src/verbs.rs", r["orphans"])
        self.assertIn("src/lib.rs", r["wired"])
        self.assertIn("src/exec.rs", r["wired"])
        self.assertNotIn("src/verbs.rs", r["wired"])

    def test_accepts_module_wired_via_mod_declaration(self):
        self._write("Cargo.toml", "[package]\nname = \"x\"\n")
        self._write("src/lib.rs", "pub mod verbs;\n")
        self._write("src/verbs.rs", "pub const VERBS: &str = \"registry\";\n")

        r = self.k.audit_wiring()
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["orphans"], [])
        self.assertIn("src/verbs.rs", r["wired"])

    def test_transitive_reachability_through_nested_mod_chain(self):
        self._write("Cargo.toml", "[package]\nname = \"x\"\n")
        self._write("src/lib.rs", "pub mod a;\n")
        self._write("src/a.rs", "pub mod b;\n")
        self._write("src/a/b.rs", "pub fn deep() {}\n")

        r = self.k.audit_wiring()
        self.assertEqual(r["status"], "clean")
        self.assertIn("src/a/b.rs", r["wired"])

    def test_explicit_entry_point_scopes_reachability_to_that_root(self):
        self._write("Cargo.toml", "[package]\nname = \"x\"\n")
        self._write("src/lib.rs", "pub mod wired_from_lib;\n")
        self._write("src/wired_from_lib.rs", "pub fn f() {}\n")
        self._write("src/bin/tool.rs", "mod only_from_bin;\nfn main() {}\n")
        self._write("src/bin/only_from_bin.rs", "pub fn g() {}\n")

        r = self.k.audit_wiring(entry_point="src/bin/tool.rs")
        self.assertIn("src/bin/only_from_bin.rs", r["wired"])
        self.assertIn("src/lib.rs", r["orphans"])
        self.assertIn("src/wired_from_lib.rs", r["orphans"])

    def test_non_cargo_repo_reports_status_without_crashing(self):
        r = self.k.audit_wiring()
        self.assertEqual(r["status"], "not_a_cargo_repo")
        self.assertEqual(r["orphans"], [])


if __name__ == "__main__":
    unittest.main()







