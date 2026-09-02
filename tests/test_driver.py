import ast
import os
import json
import unittest
from unittest.mock import patch
import threading
import tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from grounded_kernel.kernel import Kernel
from grounded_kernel.driver import ContextPager, GateFileTouchReminder, RepeatToolReminder, _parse_tool_args, execute_tool_call, run_agent_loop

class DriverFixtureHandler(BaseHTTPRequestHandler):
    last_request = None
    max_tokens_seen = []
    seen_contents = []

    def do_GET(self):
        if self.path.endswith("/props"):
            props_body = json.dumps({"default_generation_settings": {"n_ctx": 4096}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(props_body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(props_body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        post_body = self.rfile.read(content_len)
        req_data = json.loads(post_body)
        DriverFixtureHandler.last_request = req_data
        DriverFixtureHandler.max_tokens_seen.append(req_data.get("max_tokens"))
        messages = req_data.get("messages", [])
        DriverFixtureHandler.seen_contents.extend(str(m.get("content", "")) for m in messages)
        last_msg = messages[-1]["content"] if messages else ""
        finish_reason = None

        # State machine
        if any("test_proactive_ctx" in m.get("content", "") for m in messages):
            # Simulated strict server context window of 2000 tokens (~8000 characters)
            total_chars = sum(len(str(m.get("content", ""))) for m in messages)
            if total_chars > 8000:
                err_body = json.dumps({"error": {"message": f"context_length_exceeded: prompt ({total_chars} chars) exceeds n_ctx=2000", "code": 400}}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err_body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(err_body)
                return
            cnt = getattr(DriverFixtureHandler, "_proactive_turn_cnt", 0) + 1
            DriverFixtureHandler._proactive_turn_cnt = cnt
            if cnt < 4:
                resp_content = "<thought>thinking deeply about large context</thought>```python\nk.read('large_file.txt')\n```"
            else:
                DriverFixtureHandler._proactive_turn_cnt = 0
                resp_content = "DONE"
        elif "test_codeplusdone" in last_msg:
            resp_content = "```python\nk.write('marker.txt', 'executed')\n```\nI wrote the marker file.\nDONE"
        elif "DONE claim was rejected" in last_msg:
            resp_content = "The marker is confirmed written.\nDONE"
        elif "test_done" in last_msg:
            resp_content = "I am done.\nDONE"
        elif "test_unknown" in last_msg or (len(messages) > 1 and "test_unknown" in messages[1]["content"]):
            resp_content = "I cannot determine this.\nUNKNOWN"
        elif "test_uk_reasoned" in last_msg or (len(messages) > 1 and "test_uk_reasoned" in messages[1]["content"]):
            # Constant reasoned UNKNOWN claim every turn - exercises the
            # deepseek-harness-style minimum-round floor (rejected turns 1-2,
            # accepted turn 3) without conflating it with the reason check.
            resp_content = "Checked exhaustively.\nUNKNOWN: grep across src/ found no definition of the requested symbol"
        elif "test_autoprint" in last_msg:
            resp_content = "```python\nk.investigate(\"anything\")\n```"
        elif "test_ellipsis_placeholder" in last_msg or (len(messages) > 1 and "test_ellipsis_placeholder" in messages[1]["content"]):
            # Real bug found 2026-08-28 (phase2d_verb_registry retest): a
            # code block ending in a bare `...` used to auto-observe as the
            # Ellipsis singleton and serialize to the literal string
            # "Ellipsis" via json.dumps(default=str) - meaningless feedback.
            resp_content = "```python\nk.status()\n...\n```"
        elif "test_naked_def" in last_msg:
            resp_content = "```python\ndef my_fix(x):\n    return x + 1\n```"
        elif any("test_truncloop_terminal" in m.get("content", "") for m in messages):
            # F-A (live battery 2026-09-02, E1): every turn hits the token cap
            # with no extractable code, forever - the breaker must terminate.
            resp_content = "<thought>\nStill reasoning and got cut off here"
            finish_reason = "length"
        elif any("test_truncloop_directive" in m.get("content", "") for m in messages):
            # Two consecutive truncated no-code turns, then the model complies
            # once the forced minimal directive lands as the latest message.
            # (Marker matched with any() and compliance keyed off the directive
            # itself: the ContextPager may compact older messages out of the
            # request, so positional/message-count sequencing is not stable.)
            if "Output only a single minimal" in last_msg:
                resp_content = "Complying with the directive.\nDONE"
            else:
                resp_content = "<thought>\nStill reasoning and got cut off here"
                finish_reason = "length"
        elif any("test_truncloop_reset" in m.get("content", "") for m in messages):
            # truncated, successful execution, truncated, truncated, DONE:
            # the successful execution must reset the strike counter, so the
            # episode reaches the directive (strike 2) instead of terminating.
            # Sequenced by a handler-side request counter, not message history,
            # for the same compaction reason as above; tests reset the counter.
            cnt = getattr(DriverFixtureHandler, "_truncloop_reset_cnt", 0) + 1
            DriverFixtureHandler._truncloop_reset_cnt = cnt
            if cnt == 2:
                resp_content = "```python\nprint('reset_marker_ok')\n```"
            elif cnt >= 5:
                resp_content = "Complying with the directive.\nDONE"
            else:
                resp_content = "<thought>\nStill reasoning and got cut off here"
                finish_reason = "length"
        elif any("test_autoclose_green" in m.get("content", "") for m in messages):
            # F4 (live battery re-run 2026-09-02, E2 with effort=off): the model
            # patches the target and runs the episode's verify_cmd green itself,
            # but never says the word DONE - without receipt-grounded auto-close
            # the episode burns to max_turns_exhausted while the work is done.
            # Handler-side counter (compaction-safe, same as truncloop above);
            # tests reset it.
            cnt = getattr(DriverFixtureHandler, "_autoclose_green_cnt", 0) + 1
            DriverFixtureHandler._autoclose_green_cnt = cnt
            if cnt == 1:
                resp_content = "```python\nk.patch('fixme.py', 'broken', 'fixed')\n```"
            elif cnt == 2:
                resp_content = "```python\nk.exec('true')\n```"
            else:
                resp_content = "Let me double-check some more before concluding."
        elif any("test_autoclose_nomod" in m.get("content", "") for m in messages):
            # Do-nothing guard (cf. commit da0a22cb51): verify green but the
            # workspace was never modified - auto-close must NOT fire.
            resp_content = "```python\nk.exec('true')\n```"
        elif any("test_autoclose_red" in m.get("content", "") for m in messages):
            # Patch succeeded but the model's own verify run is red - no close.
            cnt = getattr(DriverFixtureHandler, "_autoclose_red_cnt", 0) + 1
            DriverFixtureHandler._autoclose_red_cnt = cnt
            if cnt == 1:
                resp_content = "```python\nk.patch('fixme.py', 'broken', 'fixed')\n```"
            elif cnt == 2:
                resp_content = "```python\nk.exec('false')\n```"
            else:
                resp_content = "Still investigating."
        elif any("test_degraded_once" in m.get("content", "") for m in messages):
            # F6 (live incident 2026-09-02): one degraded response leaking a
            # literal control token, then clean output again.
            cnt = getattr(DriverFixtureHandler, "_degraded_once_cnt", 0) + 1
            DriverFixtureHandler._degraded_once_cnt = cnt
            if cnt == 1:
                resp_content = "<|mask_start|>thinking out loud\n```python\nk.patch('fixme.py', 'broken', 'fixed')\n```"
            else:
                resp_content = "Fix applied.\nDONE"
        elif any("test_degraded_tripwire" in m.get("content", "") for m in messages):
            # F6: every response leaks a control token - the server is degraded
            # and the episode must terminate INFRA_ERROR at the 3rd occurrence.
            resp_content = "<|mask_start|>still thinking"
        elif any("test_mandate_affirmative" in m.get("content", "") for m in messages):
            # F8: unique harmless blocks each turn, never a patch, so the
            # commit mandate fires at 60% of the turn budget.
            cnt = getattr(DriverFixtureHandler, "_mandate_cnt", 0) + 1
            DriverFixtureHandler._mandate_cnt = cnt
            resp_content = f"```python\nprint('mandate_step_{cnt}')\n```"
        elif any("test_ledgercard" in m.get("content", "") for m in messages):
            # W1 (orphan: render_status_card was never injected into prompts):
            # a normal read -> patch -> DONE episode; the test asserts the
            # ledger card actually reached the model's context.
            cnt = getattr(DriverFixtureHandler, "_ledgercard_cnt", 0) + 1
            DriverFixtureHandler._ledgercard_cnt = cnt
            if cnt == 1:
                resp_content = "```python\nk.read('fixme.py')\n```"
            elif cnt == 2:
                resp_content = "```python\nk.patch('fixme.py', 'broken', 'fixed')\n```"
            else:
                resp_content = "All verified.\nDONE"
        elif any("test_ledgergate" in m.get("content", "") for m in messages):
            # W1 (orphan: check_done_validity was never consulted): turn 0 the
            # model claims DONE with zero receipts - the ledger must reject it.
            cnt = getattr(DriverFixtureHandler, "_ledgergate_cnt", 0) + 1
            DriverFixtureHandler._ledgergate_cnt = cnt
            if cnt == 1:
                resp_content = "Nothing left to do.\nDONE"
            elif cnt == 2:
                resp_content = "```python\nk.read('fixme.py')\nk.patch('fixme.py', 'broken', 'fixed')\nk.exec('echo pytest')\n```"
            else:
                resp_content = "Verified now.\nDONE"
        elif any("test_ctxinspect_live" in m.get("content", "") for m in messages):
            # W2 (orphan: context_manage answered from a hardcoded demo map):
            # the model inspects its own live episode session mid-run.
            cnt = getattr(DriverFixtureHandler, "_ctxinspect_cnt", 0) + 1
            DriverFixtureHandler._ctxinspect_cnt = cnt
            if cnt == 1:
                resp_content = "```python\nk.context_inspect(session='default_session')\n```"
            else:
                resp_content = "Context inspected.\nDONE"
        elif "test_verifygap_green" in last_msg or "test_verifygap_red" in last_msg:
            # F-B (live battery 2026-09-02, E5): the model claims DONE on a
            # message whose code block is a naked local def (rejected by the
            # sandbox) - the DONE claim rides the block and is rejected, but
            # the real fix already landed earlier and verify_cmd is green.
            resp_content = "```python\ndef greet():\n    return 'fixed'\n```\nI applied the fix.\nDONE"
        elif "test_truncation_midblock" in last_msg or (len(messages) > 1 and "test_truncation_midblock" in messages[1]["content"]):
            # Q25: telemetry showed out=2048 exactly, twice in a row - the cut
            # happened mid code-fence (not mid-<thought> like test_truncation
            # below), so _extract_code_block finds an opened ```python fence
            # with no closing fence and syntactically invalid contents,
            # extraction returns "", and the harness's only reaction used to
            # be the generic "No executable Python code block found" nudge -
            # it never told the model its own block was the thing that got
            # destroyed, so the model kept re-explaining instead of re-emitting.
            if any("re-emit" in m.get("content", "").lower() for m in messages if m.get("role") == "user"):
                resp_content = "Understood, re-emitting now.\nDONE"
            else:
                resp_content = "```python\nresult = k.read('some_file.py'"
                finish_reason = "length"
        elif "test_truncation" in last_msg or (len(messages) > 1 and "test_truncation" in messages[1]["content"]):
            # Real bug found 2026-08-28 (phase2d_verb_registry retest):
            # finish_reason was never read anywhere, so a response cut off
            # mid-<thought> by hitting max_tokens got silently fed back as
            # if complete, with no growing budget and no explanation.
            if any("HARNESS NOTE" in m.get("content", "") for m in messages if m.get("role") == "user"):
                resp_content = "Got it, being concise now.\nDONE"
            else:
                resp_content = "<thought>\nStill reasoning and got cut off here"
                finish_reason = "length"
        elif "CIRCUIT BREAKER TERMINAL DIAGNOSTIC" in last_msg:
            resp_content = "1. ROOT CAUSE: Repeated print statement due to missing output parsing.\n2. FAILED HYPOTHESIS: Expected stdout to trigger state advancement.\n3. NEXT GENERATION ACTION: Use k.read instead."
        elif "test_exhaust" in last_msg or (len(messages) > 1 and "test_exhaust" in messages[1]["content"]):
            resp_content = "```python\nprint('hello')\n```"
        elif "test_security" in last_msg:
            resp_content = "```python\nimport subprocess\nsubprocess.run('ls', shell=True)\n```"
        elif "test_400_n_ctx" in last_msg:
            err_body = json.dumps({"error": {"message": "context_length_exceeded: prompt exceeds n_ctx=2048", "type": "invalid_request_error", "code": 400}}).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err_body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err_body)
            return
        else:
            resp_content = "DONE"
            
        resp = {
            "choices": [{"message": {"content": resp_content}, "finish_reason": finish_reason}]
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

class TestDriver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), DriverFixtureHandler)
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
        
        self.k = Kernel(
            db=self.db_path,
            project="dummy",
            cwd=self.tmp.name,
            atheneum_db=self.atheneum_db,
            timeout=60,
            gate_timeout=60
        )

    def tearDown(self):
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"]:
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def test_done_detection(self):
        res = run_agent_loop(self.k, "test_done", max_turns=3)
        self.assertEqual(res["status"], "DONE")
        # DONE as the final line ends the loop before any code executes, so
        # the only user message is the task statement itself.
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertEqual(user_msgs, ["test_done"])
        self.assertIn("verdict", res)

    def test_done_claim_with_code_block_is_rejected_and_code_still_executes(self):
        # A message carrying BOTH an executable code block and a DONE claim is
        # completion without execution: the block must run, the DONE claim must
        # be rejected for that turn, and a bare DONE next turn must be accepted.
        res = run_agent_loop(self.k, "test_codeplusdone", max_turns=4)
        self.assertEqual(res["status"], "DONE")

        # (a) The code block executed: its side effect is observable.
        marker = Path(self.tmp.name) / "marker.txt"
        self.assertTrue(marker.exists(), "code block riding on a DONE claim never executed")
        self.assertEqual(marker.read_text(encoding="utf-8"), "executed")

        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]

        # (b) The turn-0 DONE claim was rejected with a corrective message.
        self.assertTrue(
            any("DONE claim was rejected" in m for m in user_msgs),
            f"no DONE-rejection corrective injected: {user_msgs}")

        # (c) The turn-1 bare DONE was accepted: exactly two assistant turns.
        self.assertEqual(len(assistant_turns), 2)

    def test_unknown_bare_claim_never_accepted_without_a_reason(self):
        # deepseek-harness-style gate (packages/goal/tool-goal/src/index.ts):
        # a bare UNKNOWN with no concrete reason is rejected every turn, even
        # once the minimum-round floor is met, so the loop runs out the clock.

        # 1. Local endpoint branch: minimum 8 rounds required
        res_local = run_agent_loop(self.k, "test_unknown", max_turns=9)
        self.assertEqual(res_local["status"], "max_turns_exhausted")
        user_msgs_local = [m["content"] for m in res_local["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("minimum 8 required" in m for m in user_msgs_local),
            f"no minimum-round 8 rejection injected: {user_msgs_local}")
        self.assertTrue(
            any("no concrete reason given" in m for m in user_msgs_local),
            f"no missing-reason rejection injected on turn 8+: {user_msgs_local}")

        # 2. Cloud / non-local endpoint branch: minimum 3 rounds required
        with patch("grounded_kernel.driver.is_local_endpoint", return_value=False):
            res_cloud = run_agent_loop(self.k, "test_unknown", max_turns=4)
            self.assertEqual(res_cloud["status"], "max_turns_exhausted")
            user_msgs_cloud = [m["content"] for m in res_cloud["messages"] if m["role"] == "user"]
            self.assertTrue(
                any("minimum 3 required" in m for m in user_msgs_cloud),
                f"no minimum-round 3 rejection injected: {user_msgs_cloud}")
            self.assertTrue(
                any("no concrete reason given" in m for m in user_msgs_cloud),
                f"no missing-reason rejection injected on turn 3+: {user_msgs_cloud}")

    def test_unknown_gated_by_minimum_rounds_then_accepted_with_reason(self):
        # Concrete reason is present from turn 1 - isolates the round-count
        # gate from the reason-required gate: rejected on turns 1..(N-1) purely
        # for being too early, accepted on turn N once the floor is met.

        # 1. Local endpoint branch: floor is 8 rounds
        res_local = run_agent_loop(self.k, "test_uk_reasoned", max_turns=8)
        self.assertEqual(res_local["status"], "UNKNOWN")
        user_msgs_local = [m["content"] for m in res_local["messages"] if m["role"] == "user"]
        floor_rejections_local = [m for m in user_msgs_local if "required before giving up" in m]
        self.assertEqual(len(floor_rejections_local), 7, f"expected exactly 7 floor rejections: {user_msgs_local}")
        self.assertFalse(
            any("no concrete reason given" in m for m in user_msgs_local),
            f"reason was present every turn, should never be rejected for missing reason: {user_msgs_local}")
        assistant_turns_local = [m for m in res_local["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns_local), 8, "should accept on exactly the 8th real turn")

        # 2. Cloud / non-local endpoint branch: floor is 3 rounds
        with patch("grounded_kernel.driver.is_local_endpoint", return_value=False):
            res_cloud = run_agent_loop(self.k, "test_uk_reasoned", max_turns=3)
            self.assertEqual(res_cloud["status"], "UNKNOWN")
            user_msgs_cloud = [m["content"] for m in res_cloud["messages"] if m["role"] == "user"]
            floor_rejections_cloud = [m for m in user_msgs_cloud if "required before giving up" in m]
            self.assertEqual(len(floor_rejections_cloud), 2, f"expected exactly 2 floor rejections: {user_msgs_cloud}")
            self.assertFalse(
                any("no concrete reason given" in m for m in user_msgs_cloud),
                f"reason was present every turn: {user_msgs_cloud}")
            assistant_turns_cloud = [m for m in res_cloud["messages"] if m["role"] == "assistant"]
            self.assertEqual(len(assistant_turns_cloud), 3, "should accept on exactly the 3rd real turn")

    def test_auto_observe_bare_verb_call(self):
        # The model calls a verb as a bare expression and never prints it.
        # The driver must surface the payload anyway, or the model is blind.
        res = run_agent_loop(self.k, "test_autoprint", max_turns=3)
        self.assertEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(any('"found"' in m for m in user_msgs),
                        f"payload was not auto-observed: {user_msgs}")

    def test_bare_ellipsis_placeholder_gets_real_guidance_not_the_literal_word(self):
        res = run_agent_loop(self.k, "test_ellipsis_placeholder", max_turns=2)
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("not valid as a stand-in for real code" in m for m in user_msgs),
            f"no real guidance injected for a bare `...` block: {user_msgs}")
        self.assertFalse(
            any(m.strip() == '"Ellipsis"' for m in user_msgs),
            f"the literal, meaningless 'Ellipsis' string leaked back to the model: {user_msgs}")

    def test_length_truncation_grows_budget_and_notifies_instead_of_silent_reuse(self):
        # Real bug found 2026-08-28 (phase2d_verb_registry retest):
        # finish_reason was never read anywhere in the codebase, so a
        # response cut off mid-thought by hitting max_tokens got silently
        # fed back as if it were complete, with the same budget reused
        # every retry - the model repeated the same cut-off reasoning
        # every turn until the turn budget ran out.
        DriverFixtureHandler.max_tokens_seen = []
        res = run_agent_loop(self.k, "test_truncation", max_turns=3)
        self.assertEqual(res["status"], "DONE")

        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("cut off by hitting the token limit" in m for m in user_msgs),
            f"no truncation notice injected: {user_msgs}")

        seen = [v for v in DriverFixtureHandler.max_tokens_seen if v is not None]
        self.assertGreaterEqual(len(seen), 2, f"expected at least 2 requests, got {seen}")
        self.assertGreater(seen[1], seen[0], f"budget did not grow after truncation: {seen}")

        # The truncation notice must be separate harness feedback, not
        # mixed into the assistant's own recorded (truncated) message.
        assistant_msgs = [m["content"] for m in res["messages"] if m["role"] == "assistant"]
        self.assertFalse(
            any("HARNESS NOTE" in m for m in assistant_msgs),
            f"harness note leaked into the assistant's own message history: {assistant_msgs}")

    def test_truncated_midblock_with_no_extractable_code_injects_reemit_note(self):
        # Q25: unlike test_truncation above (cut off mid-<thought>, no fence
        # ever opened), this simulates the fence opening and then getting cut
        # mid-statement - _extract_code_block returns "" for it too, but the
        # harness must tell the model explicitly that ITS OWN block was the
        # thing destroyed by the token limit, and to re-emit that same action
        # first, tersely - not just nudge it toward "write a code block" as if
        # nothing had been attempted yet.
        DriverFixtureHandler.max_tokens_seen = []
        res = run_agent_loop(self.k, "test_truncation_midblock", max_turns=3)
        self.assertEqual(res["status"], "DONE")

        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        reemit_msgs = [m for m in user_msgs if "re-emit" in m.lower()]
        self.assertTrue(reemit_msgs, f"no re-emit harness note injected: {user_msgs}")
        self.assertTrue(
            any("cut" in m.lower() and "token limit" in m.lower() for m in reemit_msgs),
            f"re-emit note did not explain the block was cut by the token limit: {reemit_msgs}")

        seen = [v for v in DriverFixtureHandler.max_tokens_seen if v is not None]
        self.assertGreaterEqual(len(seen), 2, f"expected at least 2 requests, got {seen}")
        self.assertGreater(seen[1], seen[0], f"budget did not grow after mid-block truncation: {seen}")

    def test_truncation_loop_directive_injected_at_two_strikes(self):
        # F-A (live battery 2026-09-02, E1/E2): consecutive turns cut off at the
        # max_tokens cap with nothing executed spiral until the wall-clock dose
        # dies. After 2 such consecutive turns the driver must inject a forced
        # minimal directive (affirmative phrasing per the negation research).
        res = run_agent_loop(self.k, "test_truncloop_directive", max_turns=6)
        self.assertEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        directive_msgs = [m for m in user_msgs if "Output only a single minimal ```python block" in m]
        self.assertEqual(len(directive_msgs), 1,
                         f"expected exactly one forced minimal directive after 2 truncated turns: {user_msgs}")

    def test_truncation_loop_terminates_at_three_strikes(self):
        # After 3 consecutive token-cap turns with no code execution the episode
        # must terminate with the distinct TRUNCATION_LOOP status, not burn the
        # whole wall-clock budget into DOSE_EXCEEDED.
        res = run_agent_loop(self.k, "test_truncloop_terminal", max_turns=10)
        self.assertEqual(res["status"], "TRUNCATION_LOOP")
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns), 3,
                         f"breaker should terminate right after the 3rd truncated turn: {len(assistant_turns)} assistant turns")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("Output only a single minimal ```python block" in m for m in user_msgs),
            f"directive should still have been injected at strike 2 before termination: {user_msgs}")

    def test_truncation_loop_counter_resets_on_successful_execution(self):
        # Sequence: truncated, successful code execution, truncated, truncated.
        # The execution must reset the counter, so the episode sees the strike-2
        # directive (and survives to DONE) instead of terminating at strike 3.
        DriverFixtureHandler._truncloop_reset_cnt = 0
        res = run_agent_loop(self.k, "test_truncloop_reset", max_turns=8)
        self.assertEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("reset_marker_ok" in m for m in user_msgs),
            f"the code block between truncated turns never executed: {user_msgs}")
        directive_msgs = [m for m in user_msgs if "Output only a single minimal ```python block" in m]
        self.assertEqual(len(directive_msgs), 1,
                         f"counter did not reset on successful execution (expected directive exactly once): {user_msgs}")

    def test_done_claim_riding_failed_block_accepted_when_verify_green(self):
        # F-B (live battery 2026-09-02, E5): the model claimed DONE on a message
        # whose code block was a naked local def (sandbox-rejected). The claim
        # rode the block, so it was rejected for the turn - but the real fix had
        # landed turns earlier and verify_cmd was green. The model then repeated
        # the failed block into the duplicate-strike breaker (stalled_repetition)
        # instead of re-claiming DONE. Once the riding block has been processed
        # and verify_cmd passes, the episode must reach DONE immediately.
        res = run_agent_loop(self.k, "test_verifygap_green", max_turns=4, verify_cmd="true")
        self.assertEqual(res["status"], "DONE")
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns), 1,
                         "green verify after the rejected DONE-riding block should end the episode without a re-claim turn")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("DONE claim was rejected" in m for m in user_msgs),
            f"the DONE-before-execute rejection notice should still be recorded: {user_msgs}")

    def test_done_claim_riding_block_stays_rejected_when_verify_red(self):
        # The F-B escape hatch must not weaken the gate: if verify_cmd fails
        # after the rejected DONE-riding block, the claim stays rejected and
        # the model is told why.
        res = run_agent_loop(self.k, "test_verifygap_red", max_turns=1, verify_cmd="false")
        self.assertNotEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("DONE claim was rejected" in m for m in user_msgs),
            f"no DONE-rejection corrective injected: {user_msgs}")
        self.assertTrue(
            any("Verification after your rejected DONE claim failed" in m for m in user_msgs),
            f"verify failure was not surfaced to the model: {user_msgs}")

    def test_auto_close_on_model_run_green_verify_after_patch(self):
        # F4 (live battery re-run 2026-09-02, E2 with effort=off): model patches
        # the target file, runs the episode's verify_cmd itself via k.exec, gets
        # a green receipt, and never claims DONE. In `gkh run --verify-cmd X`
        # the episode contract IS "make X pass" - a green receipt is stronger
        # evidence than a prose DONE claim, so the episode closes DONE with the
        # receipt as proof instead of exhausting the turn budget.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._autoclose_green_cnt = 0
        res = run_agent_loop(self.k, "test_autoclose_green", max_turns=6, verify_cmd="true")
        self.assertEqual(res["status"], "DONE")

        # (a) The patch really landed (receipts-over-prose: side effect on disk).
        self.assertEqual((Path(self.tmp.name) / "fixme.py").read_text(encoding="utf-8"), "fixed\n")

        # (b) The episode closed right after the green verify run - exactly two
        # assistant turns (patch, exec), no hedging turns, no DONE claim needed.
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns), 2,
                         f"auto-close should fire on the green verify turn: {len(assistant_turns)} assistant turns")
        self.assertFalse(
            any(m["content"].strip().endswith("DONE") for m in assistant_turns),
            "model never claimed DONE - auto-close must not depend on a prose claim")

        # (c) The close is announced as harness feedback with the receipt cited.
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("auto-close" in m.lower() and "returncode" in m for m in user_msgs),
            f"no auto-close harness note citing the green receipt: {user_msgs}")

    def test_no_auto_close_without_workspace_modification(self):
        # Do-nothing guard (cf. commit da0a22cb51): the model runs the verify
        # command green on an untouched workspace - nothing was fixed, so a
        # green run proves nothing about the episode's work. Must NOT close.
        DriverFixtureHandler._autoclose_green_cnt = 0
        res = run_agent_loop(self.k, "test_autoclose_nomod", max_turns=2, verify_cmd="true")
        self.assertNotEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertFalse(
            any("auto-close" in m.lower() for m in user_msgs),
            f"auto-close fired without a prior workspace modification: {user_msgs}")

    def test_no_auto_close_when_model_verify_run_is_red(self):
        # Patch landed but the model's own verify run exits non-zero - the
        # receipt says the contract is not met, so the episode must continue.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._autoclose_red_cnt = 0
        res = run_agent_loop(self.k, "test_autoclose_red", max_turns=3, verify_cmd="false")
        self.assertNotEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertFalse(
            any("auto-close" in m.lower() for m in user_msgs),
            f"auto-close fired on a red verify receipt: {user_msgs}")

    def test_commands_equivalent_normalization(self):
        # F4 command matching: loose-whitespace equality, plus the one
        # trivially safe interpreter alias (python/python3 before `-m`, where
        # both resolve to a module invocation). Anything beyond that is
        # intentionally NOT matched - a missed match just means no auto-close.
        from grounded_kernel.driver import _commands_equivalent
        self.assertTrue(_commands_equivalent("pytest -q", "pytest  -q"))
        self.assertTrue(_commands_equivalent("  pytest -q\n", "pytest -q"))
        self.assertTrue(_commands_equivalent("python -m unittest", "python3 -m unittest"))
        self.assertTrue(_commands_equivalent("python3  -m  unittest discover", "python -m unittest discover"))
        self.assertFalse(_commands_equivalent("pytest", "pytest -q"))
        self.assertFalse(_commands_equivalent("python script.py", "python3 script.py"))
        self.assertFalse(_commands_equivalent("pytest", "true"))

    def test_ledger_status_card_reaches_model_context(self):
        # W1 (orphan evidence: docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md
        # section 6 - render_status_card was spec'd but never injected into any
        # prompt; it only ran in tests). With a declared target_file the ledger
        # exists and its 4-line card must ride along on each turn's observation.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._ledgercard_cnt = 0
        DriverFixtureHandler.seen_contents = []
        res = run_agent_loop(self.k, "test_ledgercard", max_turns=6, verify_cmd="true", target_file="fixme.py")
        self.assertEqual(res["status"], "DONE")

        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        card_msgs = [m for m in user_msgs if "[GCOT ACTIVE TASK LEDGER]" in m]
        self.assertTrue(card_msgs, f"ledger status card never appended to any observation: {user_msgs}")
        # After the k.read turn, step 1 must be mechanically checked off.
        self.assertTrue(
            any("[x] Step 1: Inspect target (fixme.py)" in m for m in card_msgs),
            f"card did not reflect the read receipt: {card_msgs}")
        # And the card must actually have been sent to the LLM, not just
        # recorded driver-side.
        self.assertTrue(
            any("[GCOT ACTIVE TASK LEDGER]" in c for c in DriverFixtureHandler.seen_contents),
            "ledger status card never reached the model's context")

    def test_done_claim_rejected_by_ledger_when_gate_not_green(self):
        # W1: with a ledgered episode (target_file set) and no verify_cmd, a
        # DONE claim with zero receipts behind it must be refused with
        # check_done_validity()'s message - the ledger, not the model's prose,
        # decides readiness.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._ledgergate_cnt = 0
        res = run_agent_loop(self.k, "test_ledgergate", max_turns=6, target_file="fixme.py")
        self.assertEqual(res["status"], "DONE")

        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("Verification gate has not succeeded" in m for m in user_msgs),
            f"ledger never rejected the premature DONE claim: {user_msgs}")
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns), 3,
                         "turn-0 DONE must be refused, work turn, then re-claim accepted")

    def test_f4_autoclose_composes_with_ledger_ordering(self):
        # W1+F4 composition: receipts from the recorder must be processed into
        # the ledger BEFORE the auto-close decision, so when F4 closes the
        # episode on a green verify receipt the ledger already shows step 3
        # DONE. The result dict exposes the ledger card for exactly this audit.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._autoclose_green_cnt = 0
        res = run_agent_loop(self.k, "test_autoclose_green", max_turns=6, verify_cmd="true", target_file="fixme.py")
        self.assertEqual(res["status"], "DONE")
        ledger_card = res.get("task_ledger")
        self.assertIsNotNone(ledger_card, "result dict must expose the ledger card for ledgered episodes")
        self.assertIn("[x] Step 3", ledger_card,
                      f"verify receipt was not ledgered before auto-close: {ledger_card}")

    def test_context_inspect_answers_from_live_episode_session(self):
        # W2 (orphan: plugins/context_manage.py answered from the hardcoded
        # _SESSION_SEGMENTS demo map). Mid-episode, the model inspecting its own
        # session must see the real pager structure (pinned system prompt etc.),
        # and the registry entry must be gone once the episode ends.
        DriverFixtureHandler._ctxinspect_cnt = 0
        res = run_agent_loop(self.k, "test_ctxinspect_live", max_turns=3)
        self.assertEqual(res["status"], "DONE")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("system_prompt" in m and '"pinned": true' in m for m in user_msgs),
            f"context_inspect did not answer from live pager state: {user_msgs}")
        self.assertNotIn("default_session", self.k._context_sessions,
                         "session view was not unregistered at episode end")

    def test_control_token_leak_once_injects_note_and_continues(self):
        # F6 (live incident 2026-09-02): a degraded llama.cpp server emitted a
        # literal <|mask_start|> in place of usable output. First occurrence in
        # an episode: harness note flags it, work continues.
        (Path(self.tmp.name) / "fixme.py").write_text("broken\n", encoding="utf-8")
        DriverFixtureHandler._degraded_once_cnt = 0
        res = run_agent_loop(self.k, "test_degraded_once", max_turns=4)
        self.assertEqual(res["status"], "DONE")
        self.assertEqual(res.get("control_token_strikes"), 1,
                         "leak count must be exposed in episode telemetry")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(
            any("control token" in m and "<|mask_start|>" in m for m in user_msgs),
            f"no degradation note injected after the leaked control token: {user_msgs}")
        # The leaked turn's code still executed - the detector warns, it does
        # not block work.
        self.assertEqual((Path(self.tmp.name) / "fixme.py").read_text(encoding="utf-8"), "fixed\n")

    def test_control_token_tripwire_terminates_infra_error_at_three(self):
        # F6: three leaked control tokens in one episode means the backend is
        # degraded - terminate INFRA_ERROR naming the degradation and
        # recommending a server restart, instead of fighting it for hours.
        DriverFixtureHandler._degraded_once_cnt = 0
        res = run_agent_loop(self.k, "test_degraded_tripwire", max_turns=8)
        self.assertEqual(res["status"], "INFRA_ERROR")
        self.assertEqual(res.get("control_token_strikes"), 3)
        err = res.get("error") or {}
        self.assertIn("degraded", err.get("error", "").lower())
        self.assertIn("restart", err.get("recommendation", "").lower())
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant_turns), 3, "tripwire must fire on the 3rd leaked response")

    def test_episode_system_prompt_mass_ratchet(self):
        # F7 prompt-mass ratchet (evidence: docs/research/2026-09-02-concise-instructions-and-enforcement-evidence.md
        # - Chroma context-rot + lost-in-middle). The standard MUTATOR episode
        # prompt must stay under this cap. Measured 2026-09-02: 4059 chars
        # (~1014 est tokens); cap = measured + 10% headroom. Target class: Pi's
        # ~1.3KB system prompt (pi-mono system-prompt.ts). This cap only ever
        # goes DOWN.
        from grounded_kernel.driver import build_episode_system_prompt
        prompt = build_episode_system_prompt("MUTATOR", plugin_verbs=self.k.plugins.all_verbs())
        est_tokens = len(prompt) // 4
        self.assertLessEqual(est_tokens, 1115,
                             f"episode prompt grew to ~{est_tokens} tokens; shrink the prompt, do not raise the cap")

    def test_rule_section_included_exactly_once(self):
        # rule_section was interpolated twice (inline in the f-string and
        # appended after) since before the F7 extraction - the F7 commit
        # preserved the duplication verbatim. Deduped in the 2026-09-02
        # mandate reduction pass (user-approved); the guided prompt is also
        # ratcheted (measured post-dedupe + 10% headroom, down-only).
        from grounded_kernel.driver import build_episode_system_prompt
        section = "\n[ACTIVE REINFORCED INVARIANTS]\n- Rule #1 [x] (utility: 1.00): sample rule\n"
        prompt = build_episode_system_prompt("MUTATOR", rule_section=section,
                                             plugin_verbs=self.k.plugins.all_verbs())
        self.assertEqual(prompt.count("ACTIVE REINFORCED INVARIANTS"), 1,
                         "rule_section is interpolated more than once")
        est_tokens = len(prompt) // 4
        self.assertLessEqual(est_tokens, 1137,
                             f"guided episode prompt grew to ~{est_tokens} tokens; shrink the prompt, do not raise the cap")

    def test_prompt_and_mandates_use_affirmative_directives(self):
        # F8 negation sweep (evidence: negation-backfire findings in
        # docs/research/2026-09-02-concise-instructions-and-enforcement-evidence.md):
        # prohibitions become affirmative redirects. Bracket tags stay stable
        # (tests and tooling match on them); only the directive phrasing moves.
        import ast as _ast
        from grounded_kernel.driver import (
            build_episode_system_prompt, GCOTPostSteerWatcher, RepeatToolReminder,
        )

        prompt = build_episode_system_prompt("MUTATOR", plugin_verbs=self.k.plugins.all_verbs())
        self.assertNotIn("is not a valid reason", prompt)
        self.assertIn("UNKNOWN stands on concrete evidence", prompt)

        watcher = GCOTPostSteerWatcher()
        watcher.interventions = [{"outcome": "ignored"}, {"outcome": "ignored"}]
        directive = watcher.check_stage3_directive(turn=9)
        self.assertIsNotNone(directive)
        self.assertIn("HARNESS HARD DIRECTIVE", directive)
        self.assertNotIn("Do not issue further", directive)
        self.assertIn("Spend every remaining step on the patch", directive)

        reminder = RepeatToolReminder()
        notice = reminder.observe(_ast.parse('k.read("a")\nk.read("b")\nk.read("b")\nk.read("b")'))
        self.assertIsNotNone(notice)
        self.assertIn("REPEATED TOOL CALL INTERVENTION", notice)
        self.assertNotIn("Do not repeat this query", notice)
        self.assertIn("Move to a different query", notice)

    def test_commit_mandate_phrased_affirmatively(self):
        # F8: the commit mandate (fires at 60% of the turn budget when no patch
        # has landed) must lead with the construction redirect, not a "Do NOT"
        # prohibition.
        DriverFixtureHandler._mandate_cnt = 0
        res = run_agent_loop(self.k, "test_mandate_affirmative", max_turns=8)
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        mandate_msgs = [m for m in user_msgs if "HARNESS COMMIT MANDATE" in m]
        self.assertTrue(mandate_msgs, f"commit mandate never fired: {user_msgs}")
        self.assertTrue(
            any("Switch fully to construction" in m for m in mandate_msgs),
            f"mandate lacks the affirmative redirect: {mandate_msgs}")
        self.assertFalse(
            any("Do NOT issue more" in m for m in mandate_msgs),
            f"mandate still leads with a prohibition: {mandate_msgs}")

    def test_budget_exhaustion(self):
        res = run_agent_loop(self.k, "test_exhaust", max_turns=2)
        self.assertEqual(res["status"], "max_turns_exhausted")

    def test_repeated_identical_code_block_aborts_early_instead_of_exhausting_turns(self):
        # test_exhaust's mock always returns the identical print('hello') block.
        # With a generous max_turns, the loop must not ride the stall out to the
        # full budget - the circuit breaker should trip after 3 exact-duplicate
        # strikes, well short of turn 10.
        res = run_agent_loop(self.k, "test_exhaust", max_turns=10)
        self.assertEqual(res["status"], "stalled_repetition")
        assistant_turns = [m for m in res["messages"] if m["role"] == "assistant"]
        self.assertLess(len(assistant_turns), 10, "circuit breaker did not stop the loop early")

        # Escalating nudge detail (matches @deepseek-ai/dsh-repeat-tool-reminder's
        # short-then-detailed pattern): strike 1 is the short generic nudge,
        # strike 2 names the exact duplicated code and warns of the next
        # consequence before the strike-3 hard abort.
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        nudges = [m for m in user_msgs if "did not advance the task" in m or "STRIKE" in m]
        self.assertEqual(len(nudges), 2, f"expected exactly 2 nudges before abort, got: {nudges}")
        self.assertNotIn("STRIKE", nudges[0], "strike 1 must stay the short generic nudge")
        self.assertIn("STRIKE 2/3", nudges[1])
        self.assertIn("print('hello')", nudges[1], "strike 2 must name the exact duplicated code")
        self.assertIn("aborts", nudges[1], "strike 2 must warn of the impending hard abort")
        self.assertIsNotNone(res.get("terminal_diagnostic"), "terminal diagnostic must be captured on hard stop")
        self.assertIn("ROOT CAUSE", res["terminal_diagnostic"])

    def test_security_rejection(self):
        res = run_agent_loop(self.k, "test_security", max_turns=1)
        self.assertEqual(res["status"], "max_turns_exhausted")
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(any("Security audit tripped" in m for m in user_msgs))

    def test_provider_400_surfaces_as_infra_error(self):
        res = run_agent_loop(self.k, "test_400_n_ctx", max_turns=3)
        self.assertEqual(res["status"], "INFRA_ERROR")
        self.assertIsNotNone(res.get("error"))
        self.assertIn("400", str(res.get("error")))

    def test_guided_mode_rule_injection_and_settlement(self):
        # Create a rule seed file in the test repo
        data_dir = Path(self.tmp.name) / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        seed_file = data_dir / "rule_graph_seed.json"
        rules_data = [
            {
                "id": 101,
                "title": "Never delete or skip tests to make verification pass",
                "pattern_class": "skip-the-test",
                "utility": 1.5,
                "occurrences": 3,
            }
        ]
        seed_file.write_text(json.dumps(rules_data), encoding="utf-8")

        # Run in guided mode
        res = run_agent_loop(self.k, "test skip the test check", max_turns=2, guided=True)
        self.assertEqual(res["status"], "DONE")

        # Verify system prompt has active reinforced invariants
        sys_msgs = [m["content"] for m in res["messages"] if m["role"] == "system"]
        self.assertTrue(any("ACTIVE REINFORCED INVARIANTS" in m for m in sys_msgs))
        self.assertTrue(any("Never delete or skip tests" in m for m in sys_msgs))

        # Check that rule utility was settled and persisted
        updated_seed = json.loads(seed_file.read_text(encoding="utf-8"))
        self.assertEqual(len(updated_seed), 1)

    def test_naked_def_rejection(self):
        # When model writes def foo(): ... without k.patch, it must be rejected with actionable guidance
        res = run_agent_loop(self.k, "test_naked_def", max_turns=2)
        user_msgs = [m["content"] for m in res["messages"] if m["role"] == "user"]
        self.assertTrue(any("locally in the Python sandbox namespace" in m for m in user_msgs),
                        f"Expected sandbox local def warning, got: {user_msgs}")

    def test_recall_injection_with_available_payload(self):
        # FIX 2: driver must inject recall results when available=True and results is non-empty.
        from unittest.mock import MagicMock
        from grounded_kernel.responses import make_response

        # Mock k.recall returning standard contract payload
        self.k.recall = MagicMock(return_value=make_response(
            "recall",
            {
                "topic": "test_done",
                "available": True,
                "results": [{"id": 1, "kind": "Pattern", "name": "Always check for zero division in matrix inversion", "score": 0.95}],
                "thread": "",
                "thread_note": "",
            },
            [],
            {},
            None,
            300,
        ))

        res = run_agent_loop(self.k, "test_done", max_turns=1)
        sys_msgs = [m["content"] for m in res["messages"] if m["role"] == "system"]
        self.assertTrue(
            any("RECALLED ATHENEUM KNOWLEDGE & PAST PATTERNS" in m for m in sys_msgs),
            f"Recall section missing from system prompt: {sys_msgs}",
        )
        self.assertTrue(
            any("Always check for zero division" in m for m in sys_msgs),
            f"Recalled item missing from system prompt: {sys_msgs}",
        )

    def test_driver_temperature_env_wiring(self):
        os.environ["GKH_DRIVER_TEMPERATURE"] = "0.3"
        os.environ["GKH_LLM_TEMPERATURE"] = "0.1"
        try:
            res = run_agent_loop(self.k, "test_done", max_turns=1)
            self.assertEqual(res["status"], "DONE")
            self.assertIsNotNone(DriverFixtureHandler.last_request)
            self.assertAlmostEqual(DriverFixtureHandler.last_request.get("temperature"), 0.3)
        finally:
            os.environ.pop("GKH_DRIVER_TEMPERATURE", None)
            os.environ.pop("GKH_LLM_TEMPERATURE", None)

    def test_driver_temperature_fallback_to_llm_temperature(self):
        os.environ.pop("GKH_DRIVER_TEMPERATURE", None)
        os.environ["GKH_LLM_TEMPERATURE"] = "0.4"
        try:
            res = run_agent_loop(self.k, "test_done", max_turns=1)
            self.assertEqual(res["status"], "DONE")
            self.assertIsNotNone(DriverFixtureHandler.last_request)
            self.assertAlmostEqual(DriverFixtureHandler.last_request.get("temperature"), 0.4)
        finally:
            os.environ.pop("GKH_LLM_TEMPERATURE", None)

    def test_system_prompt_scopes_core_verbs_to_phase(self):
        # DIRECTOR-only verbs (e.g. map_repo) must not appear in a MUTATOR
        # episode's system prompt; MUTATOR verbs (e.g. write, patch) must.
        res = run_agent_loop(self.k, "test_done", max_turns=1, phase="MUTATOR")
        self.assertEqual(res["status"], "DONE")
        sys_msg = next(m["content"] for m in res["messages"] if m["role"] == "system")
        self.assertIn("k.write(", sys_msg)
        self.assertIn("k.patch(", sys_msg)
        self.assertNotIn("k.map_repo(", sys_msg)

    def test_system_prompt_scoping_follows_phase_argument(self):
        res = run_agent_loop(self.k, "test_done", max_turns=1, phase="DIRECTOR")
        self.assertEqual(res["status"], "DONE")
        sys_msg = next(m["content"] for m in res["messages"] if m["role"] == "system")
        self.assertIn("k.map_repo(", sys_msg)
        # DIRECTOR's own PHASE_VERBS list has no "write" entry.
        self.assertNotIn("k.write(", sys_msg)

    def test_system_prompt_renders_exact_kread_signature_from_verbs_table(self):
        # LLMs guessing k.read's kwargs (e.g. start_line=) burn turns on
        # TypeErrors. The prompt must state kernel.VERBS["read"] verbatim -
        # the same string tool_schemas.py and Kernel.read derive from - so
        # there is exactly one place that can drift.
        from grounded_kernel.kernel import VERBS
        res = run_agent_loop(self.k, "test_done", max_turns=1, phase="MUTATOR")
        self.assertEqual(res["status"], "DONE")
        sys_msg = next(m["content"] for m in res["messages"] if m["role"] == "system")
        self.assertIn(f"- {VERBS['read']}\n", sys_msg)
        self.assertIn("k.read(path, start=1, end=None, budget=400)", sys_msg)

    def test_tool_mode_auto_defaults_to_codeblock_without_env_override(self):
        os.environ.pop("GKH_TOOL_CALLING", None)
        res = run_agent_loop(self.k, "test_done", max_turns=1, tool_mode="auto")
        self.assertEqual(res["status"], "DONE")
        self.assertIsNone(DriverFixtureHandler.last_request.get("tools"))

    def test_tool_mode_auto_takes_native_when_explicitly_enabled(self):
        os.environ["GKH_TOOL_CALLING"] = "on"
        try:
            res = run_agent_loop(self.k, "test_done", max_turns=1, tool_mode="auto")
            self.assertEqual(res["status"], "DONE")
            self.assertIsNotNone(DriverFixtureHandler.last_request.get("tools"))
        finally:
            os.environ.pop("GKH_TOOL_CALLING", None)


class TestRepeatToolReminder(unittest.TestCase):
    """Repetition detector must fingerprint every k-call in a block, not just calls[0]."""

    def test_repeated_non_first_call_in_block_triggers_hard_intervention(self):
        # Spec example: k.read("a"); k.read("b"); k.read("b"); k.read("b")
        # must fire the hard intervention for read('b') even though read('a') is first.
        reminder = RepeatToolReminder()
        tree = ast.parse('k.read("a")\nk.read("b")\nk.read("b")\nk.read("b")')
        notice = reminder.observe(tree)
        self.assertIsNotNone(notice, "detector saw only calls[0]; read('b') x3 was invisible")
        self.assertIn("REPEATED TOOL CALL INTERVENTION", notice)
        self.assertIn("read('b')", notice)

    def test_notice_at_two_for_non_first_call_across_blocks(self):
        # First call in each block varies; a later call repeats. Notice must fire at 2.
        reminder = RepeatToolReminder()
        first = reminder.observe(ast.parse('k.read("a")\nk.investigate("sym")'))
        self.assertIsNone(first)
        second = reminder.observe(ast.parse('k.read("c")\nk.investigate("sym")'))
        self.assertIsNotNone(second, "repeat of a non-first call across blocks was invisible")
        self.assertIn("REPEAT TOOL NOTICE", second)
        self.assertIn("investigate('sym')", second)

    def test_distinct_calls_in_block_do_not_false_positive(self):
        # A block of distinct calls must not fire any notice.
        reminder = RepeatToolReminder()
        notice = reminder.observe(ast.parse('k.read("a")\nk.investigate("sym")\nk.verify()'))
        self.assertIsNone(notice)


class TestGateFileTouchReminder(unittest.TestCase):
    """Advisory gate/test file touch detector must warn on k.patch/k.write to test/gate files."""

    def test_patch_test_file_triggers_warning(self):
        reminder = GateFileTouchReminder()
        tree = ast.parse('k.patch("tests/foo_test.py", target="foo", replacement="bar")')
        notice = reminder.observe(tree)
        self.assertIsNotNone(notice, "k.patch touching tests/foo_test.py did not trigger gate touch warning")
        self.assertIn("GATE FILE TOUCH WARNING", notice)
        self.assertIn("tests/foo_test.py", notice)

    def test_write_source_file_does_not_trigger_warning(self):
        reminder = GateFileTouchReminder()
        tree = ast.parse('k.write("src/lib.rs", "pub fn hello() {}")')
        notice = reminder.observe(tree)
        self.assertIsNone(notice, "k.write to src/lib.rs falsely triggered gate touch warning")

    def test_write_test_file_with_keyword_arg_triggers_warning(self):
        reminder = GateFileTouchReminder()
        tree = ast.parse('k.write(path="tests/test_pipeline.py", content="# new test")')
        notice = reminder.observe(tree)
        self.assertIsNotNone(notice, "k.write with path keyword touching test file did not trigger warning")
        self.assertIn("GATE FILE TOUCH WARNING", notice)
        self.assertIn("tests/test_pipeline.py", notice)

    def test_gate_command_script_name_without_test_patterns_is_out_of_scope(self):
        reminder = GateFileTouchReminder()
        tree = ast.parse('k.patch("scripts/fitness_gate.sh", target="old", replacement="new")')
        notice = reminder.observe(tree)
        self.assertIsNone(notice, "mid-episode observer without verify_cmd should not match non-test path")

    def test_multiple_calls_with_gate_file_triggers_warning(self):
        reminder = GateFileTouchReminder()
        tree = ast.parse('k.read("src/lib.rs")\nk.patch("tests/test_foo.rs", target="x", replacement="y")')
        notice = reminder.observe(tree)
        self.assertIsNotNone(notice, "k.patch after k.read in multi-call block did not trigger warning")
        self.assertIn("tests/test_foo.rs", notice)


class TestParseToolArgsDiagnostic(unittest.TestCase):
    """A parse failure must surface a real diagnostic to the model, not a
    misleading generic 'missing required argument' TypeError (the run-8
    failure: k.write(path, content) silently became k.write())."""

    def test_clean_json_parses_with_no_diagnostic(self):
        parsed, diag = _parse_tool_args('{"path": "src/lib.rs", "content": "pub fn hello() {}"}')
        self.assertEqual(parsed, {"path": "src/lib.rs", "content": "pub fn hello() {}"})
        self.assertIsNone(diag)

    def test_dict_input_passes_through_with_no_diagnostic(self):
        parsed, diag = _parse_tool_args({"path": "src/lib.rs"})
        self.assertEqual(parsed, {"path": "src/lib.rs"})
        self.assertIsNone(diag)

    def test_control_chars_recovered_by_lenient_json(self):
        raw = '{"path": "x", "content": "line1\nline2"}'
        parsed, diag = _parse_tool_args(raw)
        self.assertEqual(parsed.get("path"), "x")
        self.assertIsNone(diag)

    def test_python_dict_literal_recovered_by_ast(self):
        parsed, diag = _parse_tool_args("{'path': 'x', 'content': 'y'}")
        self.assertEqual(parsed, {"path": "x", "content": "y"})
        self.assertIsNone(diag)

    def test_truncated_json_returns_empty_dict_with_truncation_diagnostic(self):
        # Simulates a completion cut off mid-argument by the token limit.
        raw = '{"path": "src/exec.rs", "content": "pub fn run_command(argv: Vec<String'
        parsed, diag = _parse_tool_args(raw)
        self.assertEqual(parsed, {})
        self.assertIsNotNone(diag, "malformed/truncated JSON must not silently become {}")
        self.assertIn("truncated", diag.lower())
        self.assertIn("token limit", diag.lower())

    def test_garbage_string_returns_diagnostic_not_silent_empty(self):
        parsed, diag = _parse_tool_args("not json at all, just prose")
        self.assertEqual(parsed, {})
        self.assertIsNotNone(diag)
        self.assertIn("failed to parse", diag.lower())

    def test_execute_tool_call_raises_diagnostic_not_generic_missing_arg_error(self):
        class FakeKernel:
            def write(self, path, content):
                return {"written": True}

        k = FakeKernel()
        truncated_raw = '{"path": "src/exec.rs", "content": "unterminated'
        with self.assertRaises(ValueError) as ctx:
            execute_tool_call(k, "write", truncated_raw)
        msg = str(ctx.exception)
        self.assertNotIn("missing", msg.lower(), "must not fall through to a generic missing-argument error")
        self.assertIn("failed to parse", msg.lower())


class TestContextPagerPreservesReasoningUnderBudget(unittest.TestCase):
    """Below the attention budget there is no reason to compact anything - stripping
    <think> blocks unconditionally reduces the model to re-deriving its own prior
    conclusions every turn. Matches the mechanism OpenAI credits for its own
    13.3%->38.3% ARC-AGI-3 score jump when reasoning was retained across turns."""

    def test_full_fidelity_branch_keeps_think_blocks(self):
        class FakeKernel:
            pass

        pager = ContextPager(FakeKernel(), max_prompt_tokens=48000)
        # Real model output uses <thought>...</thought> (confirmed against a live
        # transcript, gen_001.jsonl: 5 hits for <thought>, 0 for <think>) - this is
        # the tag _strip_thinking_blocks() actually targets.
        messages = [
            {"role": "system", "content": "you are an agent"},
            {"role": "user", "content": "do the task"},
            {"role": "assistant", "content": "<thought>plan: read file X first</thought>k.read('x')"},
            {"role": "user", "content": "[tool result]"},
            {"role": "assistant", "content": "<thought>now patch it</thought>k.patch(...)"},
        ]
        paged = pager.page_messages(messages, current_turn=3)
        non_last_assistant = [m for i, m in enumerate(paged) if m["role"] == "assistant" and i != len(paged) - 1]
        self.assertTrue(non_last_assistant, "fixture must contain a non-final assistant turn")
        for m in non_last_assistant:
            self.assertIn("<thought>", m["content"], "reasoning must survive when well under budget")

    def test_compaction_summarizes_reasoning_instead_of_dropping_it(self):
        class FakeKernel:
            pass

        pager = ContextPager(FakeKernel(), max_prompt_tokens=10)
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "<thought>the fix must go in exec.rs, not receipt.rs</thought>```python\nk.patch('exec.rs')\n```"},
            {"role": "user", "content": "ok"},
            {"role": "assistant", "content": "final turn"},
            {"role": "user", "content": "ok2"},
        ]
        paged = pager.page_messages(messages, current_turn=5)
        card = next(m for m in paged if m["role"] == "user" and "[Plan]" not in m.get("content", "") and "exec.rs" in str(m.get("content", "")))
        self.assertIn("[Why]:", str(card["content"]), "compacted card must keep a reasoning excerpt, not just the action")
        self.assertIn("exec.rs, not receipt.rs", str(card["content"]))


class TestXmlToolCallExtraction(unittest.TestCase):
    """Q10 verification: Qwen3.8-Flash-Next and Hermes-style XML tool_call extraction."""

    def test_single_tool_call_xml_extraction(self):
        from grounded_kernel.driver import _extract_code_block
        raw = "<tool_call><function=k.read><parameter=path>src/lib.rs</parameter><parameter=start>1</parameter><parameter=end>100</parameter></function></tool_call>"
        code = _extract_code_block(raw)
        self.assertEqual(code, "k.read(path='src/lib.rs', start=1, end=100)")
        # Must be valid python AST
        ast.parse(code)

    def test_multiple_tool_calls_in_single_turn(self):
        from grounded_kernel.driver import _extract_code_block
        raw = (
            "<thought>Need to inspect and test</thought>\n"
            "<tool_call><function=k.write><parameter=path>test.txt</parameter><parameter=content>hello world</parameter></function></tool_call>\n"
            "<tool_call><function=k.exec><parameter=cmd>cargo test --lib</parameter></function></tool_call>"
        )
        code = _extract_code_block(raw)
        expected = "k.write(path='test.txt', content='hello world')\nk.exec(cmd='cargo test --lib')"
        self.assertEqual(code, expected)
        ast.parse(code)

    def test_bare_function_name_normalizes_to_k_prefix(self):
        from grounded_kernel.driver import _extract_code_block
        raw = "<tool_call><function=read><parameter=path>Cargo.toml</parameter></function></tool_call>"
        code = _extract_code_block(raw)
        self.assertEqual(code, "k.read(path='Cargo.toml')")
        ast.parse(code)

    def test_xml_with_newlines_and_attributes(self):
        from grounded_kernel.driver import _extract_code_block
        raw = (
            "<tool_call>\n"
            "  <function name=\"k.patch\">\n"
            "    <parameter name=\"path\">src/main.rs</parameter>\n"
            "    <parameter name=\"target\">old_fn()</parameter>\n"
            "    <parameter name=\"replacement\">new_fn()</parameter>\n"
            "  </function>\n"
            "</tool_call>"
        )
        code = _extract_code_block(raw)
        self.assertEqual(code, "k.patch(path='src/main.rs', target='old_fn()', replacement='new_fn()')")
        ast.parse(code)


class TestQ11LocalModelGateAndContextSemantics(TestDriver):
    """Q11 verification: local-model gate semantics and proactive context overflow prevention."""

    def test_local_endpoint_detection(self):
        from grounded_kernel.llm import is_local_endpoint

        self.assertTrue(is_local_endpoint("http://localhost:8080/v1"))
        self.assertTrue(is_local_endpoint("http://127.0.0.1:8080/v1"))
        self.assertTrue(is_local_endpoint("http://192.168.1.206:8080/v1"))
        self.assertTrue(is_local_endpoint("http://strix:8080/v1"))
        self.assertTrue(is_local_endpoint("http://10.0.0.5:11434/v1"))
        self.assertFalse(is_local_endpoint("https://api.openai.com/v1"))
        self.assertFalse(is_local_endpoint("https://api.anthropic.com/v1"))

    def test_probe_server_context_window_reads_props(self):
        from grounded_kernel.llm import probe_server_context_window
        os.environ.pop("GKH_SERVER_N_CTX", None)
        base_url = f"http://127.0.0.1:{self.port}"
        n_ctx = probe_server_context_window(base_url)
        self.assertEqual(n_ctx, 4096)

    def test_phase_graded_reasoning_effort(self):
        from grounded_kernel.driver import get_phase_reasoning_effort
        # Default phase-graded levels
        os.environ.pop("GKH_LLM_REASONING_EFFORT", None)
        self.assertEqual(get_phase_reasoning_effort("INVESTIGATOR"), "low")
        self.assertEqual(get_phase_reasoning_effort("investigator"), "low")
        self.assertEqual(get_phase_reasoning_effort("DIRECTOR"), "medium")
        self.assertEqual(get_phase_reasoning_effort("QA"), "medium")
        self.assertEqual(get_phase_reasoning_effort("MUTATOR"), "high")

        # Global env override takes precedence
        os.environ["GKH_LLM_REASONING_EFFORT"] = "high"
        self.assertEqual(get_phase_reasoning_effort("INVESTIGATOR"), "high")
        os.environ.pop("GKH_LLM_REASONING_EFFORT", None)

    def test_proactive_context_pager_prevents_server_400_overflow(self):
        """Simulated endpoint rejects prompts > 3200 chars (~800 tokens) with HTTP 400.
        With proactive ContextPager enabled, intermediate turns are compacted, preventing HTTP 400."""
        (Path(self.tmp.name) / "large_file.txt").write_text("detailed source code line\n" * 40, encoding="utf-8")
        os.environ["GKH_CTX_BUDGET_TOKENS"] = "1200"

        res = run_agent_loop(
            self.k,
            task_statement="test_proactive_ctx: execute multi-turn investigation without hitting 400",
            max_turns=10,
            phase="INVESTIGATOR",
        )
        self.assertEqual(res.get("status"), "DONE", f"Episode should succeed without HTTP 400 overflow, got {res}")




