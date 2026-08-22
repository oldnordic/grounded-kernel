"""Phase XXXV battery tests — pre-registered spec tests 5 and 6.

Test 5 (driver integration): a scripted model that loops
``k.calc("1+1")`` three times through the battery runner's bound-verb
surface must trigger the hard RepeatToolReminder intervention at the 3rd
identical call.

Test 6 (leak-check): battery content planted in the initial store file
must be caught by the runner's leak-check before any task runs.

The runner module (scripts/run_phase35_battery.py) is loaded by path so
the tests exercise the exact artifact used for the measured run.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from grounded_kernel.driver import run_agent_loop

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNER_PATH = REPO_ROOT / "scripts" / "run_phase35_battery.py"
BRIDGE = Path("/home/feanor/Projects/memoria/target/release/phase35_bridge")

needs_bridge = unittest.skipUnless(
    BRIDGE.exists(), f"phase35_bridge binary missing at {BRIDGE}"
)


def _load_runner():
    spec = importlib.util.spec_from_file_location("run_phase35_battery", RUNNER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load battery runner at {RUNNER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RepetitionFixtureHandler(BaseHTTPRequestHandler):
    """Scripted model: k.calc("1+1") three times in three distinct code
    blocks (a verbatim-identical block would trip duplicate-block rejection
    instead), then a bare DONE."""

    BLOCKS = [
        '```python\nk.calc("1+1")\n```',
        '```python\nr = k.calc("1+1")\nprint(r.payload)\n```',
        '```python\nr2 = k.calc("1+1")\nprint(r2.payload)\n```',
    ]

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        req_data = json.loads(self.rfile.read(content_len))
        messages = req_data.get("messages", [])
        # State comes from the observation text, not turn counting: the
        # ContextPager compacts older turns once the transcript grows, so
        # assistant-role message counts are not a stable clock.
        user_text = "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")
        if "[REPEATED TOOL CALL INTERVENTION]" in user_text:
            resp_content = "The certified answer is 2.\nDONE"
        elif "[REPEAT TOOL NOTICE]" in user_text:
            resp_content = self.BLOCKS[2]
        elif '"answer"' in user_text:
            resp_content = self.BLOCKS[1]
        else:
            resp_content = self.BLOCKS[0]
        body = json.dumps(
            {"choices": [{"message": {"content": resp_content}}]}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestRepetitionIntervention(unittest.TestCase):
    """Spec test 5: scripted k.calc("1+1") x3 fires the hard intervention."""

    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), RepetitionFixtureHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.runner = _load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Fake bridge: real executable on disk, driven through the receipts
        # layer by the plugin exactly like the real binary.
        self.fake_bridge = Path(self.tmp.name) / "fake_bridge.sh"
        self.fake_bridge.write_text(
            "#!/bin/sh\necho '{\"answer\":{\"Exact\":\"2\"}}'\n", encoding="utf-8"
        )
        self.fake_bridge.chmod(self.fake_bridge.stat().st_mode | stat.S_IXUSR)
        self._saved_env = {
            key: os.environ.get(key)
            for key in (
                "GKH_LLM_BASE_URL",
                "GKH_LLM_API_KEY",
                "GKH_LLM_MODEL",
                "GKH_MEMORIA_BRIDGE",
                "GKH_MEMORIA_STORE",
            )
        }
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.port}"
        os.environ["GKH_LLM_API_KEY"] = "test-key"
        os.environ["GKH_LLM_MODEL"] = "scripted-model"
        os.environ["GKH_MEMORIA_BRIDGE"] = str(self.fake_bridge)
        os.environ["GKH_MEMORIA_STORE"] = str(Path(self.tmp.name) / "store.json")

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_third_identical_calc_fires_hard_intervention(self):
        call_log = []
        k = self.runner.make_battery_kernel(cwd=self.tmp.name, call_log=call_log)
        res = run_agent_loop(
            k,
            "repetition fixture: compute 1+1",
            max_turns=6,
            audit_on_done=False,
            auto_evolve=False,
        )
        self.assertEqual(res["status"], "DONE", res.get("error"))
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        hard = [m for m in user_msgs if "[REPEATED TOOL CALL INTERVENTION]" in m]
        self.assertTrue(
            hard, f"no hard intervention fired on the 3rd identical call: {user_msgs}"
        )
        self.assertIn("calc('1+1')", hard[0])
        notice = [m for m in user_msgs if "[REPEAT TOOL NOTICE]" in m]
        self.assertTrue(notice, "the count-2 advisory notice never fired")
        # The bound verb surface really routed three calls to the bridge.
        calc_calls = [c for c in call_log if c["verb"] == "calc"]
        self.assertEqual(len(calc_calls), 3, call_log)
        for call in calc_calls:
            self.assertEqual(call["args"], ["1+1"])
            self.assertEqual(call["payload"].get("answer"), "2")


class CavemanFixtureHandler(BaseHTTPRequestHandler):
    """Scripted model for the caveman line protocol. ``RESPONDER`` maps the
    accumulated user-role text (task + harness observations) to the model's
    next single-line (or deliberately multi-line/prose) reply."""

    RESPONDER = staticmethod(lambda user_text: "DONE")

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        req_data = json.loads(self.rfile.read(content_len))
        messages = req_data.get("messages", [])
        user_text = "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")
        resp_content = type(self).RESPONDER(user_text)
        body = json.dumps(
            {"choices": [{"message": {"content": resp_content}}]}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CavemanTestBase(unittest.TestCase):
    """Shared scaffolding: local scripted-model server + fake bridge + env."""

    RESPONDER = staticmethod(lambda user_text: "DONE")

    @classmethod
    def setUpClass(cls):
        handler = type(
            "CavemanHandler", (CavemanFixtureHandler,), {"RESPONDER": cls.RESPONDER}
        )
        cls.server = HTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.runner = _load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake_bridge = Path(self.tmp.name) / "fake_bridge.sh"
        self.fake_bridge.write_text(
            "#!/bin/sh\necho '{\"answer\":{\"Exact\":\"2\"}}'\n", encoding="utf-8"
        )
        self.fake_bridge.chmod(self.fake_bridge.stat().st_mode | stat.S_IXUSR)
        self._saved_env = {
            key: os.environ.get(key)
            for key in (
                "GKH_LLM_BASE_URL",
                "GKH_LLM_API_KEY",
                "GKH_LLM_MODEL",
                "GKH_MEMORIA_BRIDGE",
                "GKH_MEMORIA_STORE",
            )
        }
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.port}"
        os.environ["GKH_LLM_API_KEY"] = "test-key"
        os.environ["GKH_LLM_MODEL"] = "scripted-model"
        os.environ["GKH_MEMORIA_BRIDGE"] = str(self.fake_bridge)
        os.environ["GKH_MEMORIA_STORE"] = str(Path(self.tmp.name) / "store.json")

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def drive(self, task_text="caveman fixture task", max_turns=6):
        call_log = []
        k = self.runner.make_battery_kernel(cwd=self.tmp.name, call_log=call_log)
        res = self.runner.run_caveman_loop(
            k, task_text, max_turns=max_turns, call_log=call_log, log_mark=0
        )
        return res, call_log


class TestCavemanGarbageRejection(CavemanTestBase):
    """Caveman amendment test (a): prose/garbage lines get one-line corrective
    rejections restating the grammar and never execute a verb."""

    RESPONDER = staticmethod(
        lambda user_text: "The answer is definitely 2, I computed it in my head."
    )

    def test_prose_never_executes_and_is_rejected_in_one_line(self):
        res, call_log = self.drive(max_turns=4)
        self.assertEqual(res["status"], "max_turns", res.get("error"))
        self.assertEqual(call_log, [], f"a prose line executed a verb: {call_log}")
        observations = [m["content"] for m in res["messages"] if m["role"] == "user"][1:]
        self.assertEqual(len(observations), 4, observations)
        for obs in observations:
            self.assertIn("[PROTOCOL REJECTION]", obs)
            self.assertIn("CALC: <expr>", obs)
            self.assertIn("DONE", obs)
            self.assertNotIn("\n", obs, f"corrective rejection must be one line: {obs!r}")


class TestCavemanDoneGate(CavemanTestBase):
    """Caveman amendment test (b): DONE before ANSWER is rejected; DONE after
    ANSWER is accepted. ANSWER matching a certified engine value this task is
    labeled CERTIFIED; otherwise GENERATED."""

    @staticmethod
    def RESPONDER(user_text):
        if "ANSWER recorded" in user_text:
            return "DONE"
        if "certified exact answer" in user_text:
            return "ANSWER: 2"
        if "DONE claim was rejected" in user_text:
            return "CALC: 1+1"
        return "DONE"

    def test_done_before_answer_rejected_then_accepted_after(self):
        res, call_log = self.drive(max_turns=6)
        self.assertEqual(res["status"], "DONE", res.get("error"))
        observations = [m["content"] for m in res["messages"] if m["role"] == "user"][1:]
        self.assertIn("Your DONE claim was rejected", observations[0])
        self.assertTrue(
            any("ANSWER recorded" in obs and "CERTIFIED" in obs for obs in observations),
            f"ANSWER after a certified calc must be labeled CERTIFIED: {observations}",
        )
        self.assertEqual(res["answer_provenance"], "CERTIFIED")
        self.assertEqual(res["final_answer_override"], "2")
        calc_calls = [c for c in call_log if c["verb"] == "calc"]
        self.assertEqual(len(calc_calls), 1, call_log)


class TestCavemanGeneratedAnswer(CavemanTestBase):
    """An ANSWER with no certified engine value this task is labeled GENERATED,
    and DONE after it is still accepted (the gate is answer-stated, not certified)."""

    @staticmethod
    def RESPONDER(user_text):
        if "ANSWER recorded" in user_text:
            return "DONE"
        return "ANSWER: 42"

    def test_uncertified_answer_is_labeled_generated(self):
        res, call_log = self.drive(max_turns=4)
        self.assertEqual(res["status"], "DONE", res.get("error"))
        self.assertEqual(res["answer_provenance"], "GENERATED")
        self.assertEqual(res["final_answer_override"], "42")
        self.assertEqual(call_log, [], call_log)
        observations = [m["content"] for m in res["messages"] if m["role"] == "user"][1:]
        self.assertTrue(
            any("ANSWER recorded" in obs and "GENERATED" in obs for obs in observations),
            observations,
        )


class TestCavemanRepetition(CavemanTestBase):
    """Caveman amendment test (c): an induced-repetition script firing
    CALC: 1+1 three times gets the advisory notice at 2 and the hard
    intervention at the 3rd identical line — the driver's thresholds."""

    @staticmethod
    def RESPONDER(user_text):
        if "ANSWER recorded" in user_text:
            return "DONE"
        if "[REPEATED TOOL CALL INTERVENTION]" in user_text:
            return "ANSWER: 2"
        return "CALC: 1+1"

    def test_third_identical_calc_fires_hard_intervention(self):
        res, call_log = self.drive(max_turns=8)
        self.assertEqual(res["status"], "DONE", res.get("error"))
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        notice = [m for m in user_msgs if "[REPEAT TOOL NOTICE]" in m]
        hard = [m for m in user_msgs if "[REPEATED TOOL CALL INTERVENTION]" in m]
        self.assertTrue(notice, "the count-2 advisory notice never fired")
        self.assertTrue(hard, "no hard intervention fired on the 3rd identical line")
        self.assertIn("calc('1+1')", hard[0])
        calc_calls = [c for c in call_log if c["verb"] == "calc"]
        self.assertEqual(len(calc_calls), 3, call_log)
        for call in calc_calls:
            self.assertEqual(call["args"], ["1+1"])
            self.assertEqual(call["payload"].get("answer"), "2")


class TestCavemanPackedAnswerDone(CavemanTestBase):
    """FM-C2: two-line ANSWER+DONE packing.

    A model turn emitting ANSWER line followed by DONE line must be accepted:
    candidate_answer set, answer_provenance evaluated, status DONE.
    Other two-line replies (e.g. CALC+DONE, ANSWER+CALC, or invalid grammar)
    remain protocol rejections.
    """

    @staticmethod
    def RESPONDER(user_text):
        if "certified exact answer" in user_text:
            return "ANSWER: 2\nDONE"
        return "CALC: 1+1"

    def test_packed_answer_done_accepted_and_terminates(self):
        res, call_log = self.drive(max_turns=4)
        self.assertEqual(res["status"], "DONE", res.get("error"))
        self.assertEqual(res["final_answer_override"], "2")
        self.assertEqual(res["answer_provenance"], "CERTIFIED")
        calc_calls = [c for c in call_log if c["verb"] == "calc"]
        self.assertEqual(len(calc_calls), 1, call_log)
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertFalse(any("[PROTOCOL REJECTION]" in m for m in user_msgs), user_msgs)


class TestCavemanPackedOtherMultiLineRejected(CavemanTestBase):
    """Multi-line turns other than ANSWER+DONE are rejected with [PROTOCOL REJECTION]."""

    @staticmethod
    def RESPONDER(user_text):
        return "CALC: 1+1\nDONE"

    def test_packed_calc_done_rejected(self):
        res, call_log = self.drive(max_turns=3)
        self.assertEqual(res["status"], "max_turns", res.get("error"))
        self.assertEqual(call_log, [], "CALC+DONE must not execute")
        observations = [m["content"] for m in res["messages"] if m["role"] == "user"][1:]
        for obs in observations:
            self.assertIn("[PROTOCOL REJECTION]", obs)


@needs_bridge
class TestLeakCheck(unittest.TestCase):
    """Spec test 6: planted battery content in the initial store is caught."""

    def setUp(self):
        self.runner = _load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_planted_battery_claim_is_flagged(self):
        battery = self.runner.generate_battery()
        memorize_tasks = [t for t in battery if t["kind"] == "memorize"]
        self.assertTrue(memorize_tasks, "battery has no memorize tasks to plant")
        planted = memorize_tasks[0]["meta"]["claim"]
        store = Path(self.tmp.name) / "store.json"
        store.write_text(
            json.dumps(
                {
                    "format": "phase35-memory-store-v1",
                    "items": [planted],
                    "reinforcement": [1],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        leaks = self.runner.check_store_leak(store, battery)
        self.assertTrue(leaks, f"planted claim {planted!r} was not caught")
        self.assertTrue(
            any(memorize_tasks[0]["id"] in leak for leak in leaks),
            f"leak report does not name the leaked task: {leaks}",
        )

    def test_empty_or_missing_store_is_clean(self):
        battery = self.runner.generate_battery()
        missing = Path(self.tmp.name) / "absent.json"
        self.assertEqual(self.runner.check_store_leak(missing, battery), [])
        empty = Path(self.tmp.name) / "empty.json"
        empty.write_text(
            json.dumps(
                {"format": "phase35-memory-store-v1", "items": [], "reinforcement": []}
            )
            + "\n",
            encoding="utf-8",
        )
        self.assertEqual(self.runner.check_store_leak(empty, battery), [])


@needs_bridge
class TestBatteryArtifactShape(unittest.TestCase):
    """The frozen artifact: seed-42 deterministic, 20 tasks, frozen mix."""

    def setUp(self):
        self.runner = _load_runner()

    def test_generate_is_deterministic(self):
        first = self.runner.serialize_battery(self.runner.generate_battery())
        second = self.runner.serialize_battery(self.runner.generate_battery())
        self.assertEqual(first, second, "seed-42 generation is not byte-deterministic")

    def test_frozen_mix_and_ids(self):
        battery = self.runner.generate_battery()
        self.assertEqual(len(battery), 20)
        kinds = {}
        for task in battery:
            kinds[task["kind"]] = kinds.get(task["kind"], 0) + 1
            self.assertTrue(task["id"])
            self.assertTrue(task["prompt"])
            self.assertIn(task["check"]["type"], ("contains", "abstain"))
        self.assertEqual(kinds.get("single_calc"), 5)
        self.assertEqual(kinds.get("multi_calc"), 4)
        self.assertEqual(kinds.get("memorize"), 3)
        self.assertEqual(kinds.get("recollect"), 3)
        self.assertEqual(kinds.get("abstain"), 3)
        self.assertEqual(kinds.get("induced_repetition"), 2)
        # Every memorize target is recalled by a LATER task (P-d ordering).
        positions = {t["id"]: i for i, t in enumerate(battery)}
        for task in battery:
            if task["kind"] == "recollect":
                self.assertGreater(
                    positions[task["id"]],
                    positions[task["meta"]["target_task"]],
                    f"{task['id']} recalls before its target was memorized",
                )

    def test_engine_parity_fixture(self):
        parity = self.runner.engine_parity()
        self.assertTrue(parity["envelope_abstain"], parity)
        self.assertTrue(parity["exact_parity"], parity)


if __name__ == "__main__":
    unittest.main()
