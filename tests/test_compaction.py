"""Phase 3 (gkh_dsh_parity): CCR disk cache, model-free tool-result pruner, CompactionEngine."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.compaction import (
    CCRIntegrityError,
    CCRStore,
    CompactionEngine,
    assert_balanced,
    estimate_tokens,
    is_context_overflow,
)


def _big_stdout(lines=3000, error_at=(1234, 2345)):
    out = []
    for i in range(1, lines + 1):
        if i in error_at:
            out.append(f"error[E0308]: mismatched types at line {i}")
        else:
            out.append(f"   Compiling crate_{i} v0.1.{i} (/work/crate_{i})")
    return "\n".join(out)


class TestCCRStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CCRStore(Path(self.tmp.name) / ".gkh" / "cache" / "ccr")

    def tearDown(self):
        self.tmp.cleanup()

    def test_put_is_content_addressed_and_roundtrips(self):
        text = "alpha\nbeta\ngamma\n"
        receipt = self.store.put(text)
        self.assertEqual(receipt.sha256, hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(receipt.lines, 3)
        self.assertEqual(receipt.bytes, len(text.encode()))
        self.assertTrue(receipt.path.exists())
        self.assertEqual(receipt.path.name, f"{receipt.sha256}.txt")
        self.assertEqual(self.store.get(receipt.sha256), text)

    def test_put_is_idempotent(self):
        a = self.store.put("same\n")
        b = self.store.put("same\n")
        self.assertEqual(a.sha256, b.sha256)
        self.assertEqual(len(list(self.store.root.glob("*.txt"))), 1)

    def test_slice_is_one_based_inclusive(self):
        receipt = self.store.put("l1\nl2\nl3\nl4\nl5\n")
        self.assertEqual(self.store.slice(receipt.sha256, 2, 4), "l2\nl3\nl4")
        self.assertEqual(self.store.slice(receipt.sha256, 4), "l4\nl5")

    def test_tampered_entry_is_detected_on_read(self):
        receipt = self.store.put("trusted\n")
        receipt.path.write_text("forged\n")
        with self.assertRaises(CCRIntegrityError):
            self.store.get(receipt.sha256)

    def test_invalid_or_traversal_sha_rejected(self):
        for bad in ("../../etc/passwd", "abc", "z" * 64, ""):
            with self.assertRaises(ValueError):
                self.store.get(bad)

    def test_unknown_sha_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.store.get("0" * 64)

    def test_size_cap_evicts_oldest_entries_first(self):
        import os
        import time
        store = CCRStore(Path(self.tmp.name) / "capped", max_bytes=2500)
        first = store.put("a" * 1000)
        os.utime(first.path, (time.time() - 100, time.time() - 100))
        second = store.put("b" * 1000)
        third = store.put("c" * 1000)
        remaining = {p.stem for p in store.root.glob("*.txt")}
        self.assertNotIn(first.sha256, remaining)
        self.assertIn(second.sha256, remaining)
        self.assertIn(third.sha256, remaining)


class TestToolResultPruner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CCRStore(Path(self.tmp.name) / ".gkh" / "cache" / "ccr")
        self.engine = CompactionEngine(self.store, threshold_tokens=2000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_small_output_is_returned_unchanged_and_not_cached(self):
        content = json.dumps({"payload": {"stdout": "ok\n", "returncode": 0}})
        self.assertEqual(self.engine.prune_observation(content), content)
        self.assertEqual(list(self.store.root.glob("*.txt")) if self.store.root.exists() else [], [])

    def test_large_json_stdout_is_pruned_preserving_exit_code_and_errors(self):
        stdout = _big_stdout()
        content = json.dumps({"verb": "exec", "payload": {"command": "cargo build", "returncode": 101, "stdout": stdout, "stderr": ""}})
        pruned = self.engine.prune_observation(content)
        data = json.loads(pruned)
        self.assertEqual(data["payload"]["returncode"], 101)
        self.assertEqual(data["payload"]["command"], "cargo build")
        out = data["payload"]["stdout"]
        self.assertLess(estimate_tokens(pruned), estimate_tokens(content) // 5)
        self.assertLess(estimate_tokens(out), 2000)
        self.assertIn("error[E0308]: mismatched types at line 1234", out)
        self.assertIn("error[E0308]: mismatched types at line 2345", out)
        self.assertIn("crate_1 ", out)       # head kept
        self.assertIn("crate_3000 ", out)    # tail kept
        self.assertNotIn("crate_1500 ", out)  # middle pruned

    def test_ccr_footer_sha_matches_cached_original_exactly(self):
        stdout = _big_stdout()
        content = json.dumps({"payload": {"returncode": 0, "stdout": stdout}})
        out = json.loads(self.engine.prune_observation(content))["payload"]["stdout"]
        sha = hashlib.sha256(stdout.encode()).hexdigest()
        self.assertIn(sha, out)
        self.assertIn(f".gkh/cache/ccr/{sha}.txt", out)
        self.assertEqual(self.store.get(sha), stdout)
        self.assertEqual(self.store.slice(sha, 1234, 1234), "error[E0308]: mismatched types at line 1234")

    def test_read_content_field_is_never_pruned(self):
        source = "\n".join(f"def f{i}(): return {i}" for i in range(4000))
        content = json.dumps({"payload": {"path": "big.py", "content": source}})
        self.assertEqual(self.engine.prune_observation(content), content)

    def test_plain_text_observation_pruned_and_exit_line_kept(self):
        text = _big_stdout() + "\nprocess finished with exit code 3"
        pruned = self.engine.prune_observation(text)
        self.assertLess(estimate_tokens(pruned), 2100)
        self.assertIn("exit code 3", pruned)
        self.assertIn("error[E0308]: mismatched types at line 1234", pruned)
        self.assertIn("ccr", pruned.lower())

    def test_single_giant_line_is_bounded(self):
        blob = "x" * 200_000
        pruned = self.engine.prune_observation(blob)
        self.assertLess(estimate_tokens(pruned), 2100)
        sha = hashlib.sha256(blob.encode()).hexdigest()
        self.assertEqual(self.store.get(sha), blob)

    def test_pruning_is_deterministic_and_stable_under_reapplication(self):
        content = json.dumps({"payload": {"returncode": 0, "stdout": _big_stdout()}})
        once = self.engine.prune_observation(content)
        self.assertEqual(once, self.engine.prune_observation(content))
        self.assertEqual(self.engine.prune_observation(once), once)

    def test_disabled_threshold_returns_input(self):
        engine = CompactionEngine(self.store, threshold_tokens=0)
        text = _big_stdout()
        self.assertEqual(engine.prune_observation(text), text)

    def test_k_read_retrieves_exact_slice_of_cached_original(self):
        """Reversibility through an existing verb: no new tool schema needed."""
        from grounded_kernel.kernel import Kernel
        with tempfile.TemporaryDirectory() as td:
            k = Kernel(project="gkh-rust", cwd=td, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)
            engine = CompactionEngine(CCRStore(Path(td) / ".gkh" / "cache" / "ccr"), threshold_tokens=2000)
            stdout = _big_stdout()
            out = json.loads(engine.prune_observation(json.dumps({"payload": {"returncode": 0, "stdout": stdout}})))
            footer_path = [t for t in out["payload"]["stdout"].split() if t.startswith(".gkh/cache/ccr/")][0].rstrip("'),.")
            resp = k.read(footer_path, 1234, 1234)
            self.assertTrue(resp.payload["available"], resp.payload)
            self.assertIn("error[E0308]: mismatched types at line 1234", resp.payload["content"])


class TestMessageCompaction(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CCRStore(Path(self.tmp.name) / ".gkh" / "cache" / "ccr")
        self.engine = CompactionEngine(self.store, threshold_tokens=2000)

    def tearDown(self):
        self.tmp.cleanup()

    def _history(self, groups=6, size=3000):
        messages = [
            {"role": "system", "content": "SYSTEM PROMPT"},
            {"role": "user", "content": "TASK: fix it"},
        ]
        for i in range(groups):
            messages.append({
                "role": "assistant",
                "content": f"step {i}",
                "tool_calls": [
                    {"id": f"c{i}a", "type": "function", "function": {"name": "exec", "arguments": "{}"}},
                    {"id": f"c{i}b", "type": "function", "function": {"name": "exec", "arguments": "{}"}},
                ],
            })
            for tag in ("a", "b"):
                messages.append({
                    "role": "tool",
                    "tool_call_id": f"c{i}{tag}",
                    "name": "exec",
                    "content": json.dumps({"payload": {"returncode": i, "stdout": _big_stdout(size, error_at=(7,))}}),
                })
        return messages

    def test_assert_balanced_detects_orphans(self):
        history = self._history(2, 10)
        assert_balanced(history)
        with self.assertRaises(ValueError):
            assert_balanced(history[:-1])  # tool result missing
        with self.assertRaises(ValueError):
            assert_balanced([history[0], history[1], history[3]])  # tool result without call

    def test_prune_pass_shrinks_without_dropping_or_reordering_messages(self):
        history = self._history()
        before_tokens = sum(estimate_tokens(m["content"]) for m in history)
        result = self.engine.compact_messages(history)
        self.assertEqual(len(result.messages), len(history))
        assert_balanced(result.messages)
        self.assertEqual([m["role"] for m in result.messages], [m["role"] for m in history])
        self.assertEqual(
            [m.get("tool_call_id") for m in result.messages], [m.get("tool_call_id") for m in history]
        )
        self.assertLess(sum(estimate_tokens(m["content"]) for m in result.messages), before_tokens // 5)
        for original, compacted in zip(history, result.messages):
            if original["role"] == "tool":
                self.assertEqual(
                    json.loads(compacted["content"])["payload"]["returncode"],
                    json.loads(original["content"])["payload"]["returncode"],
                )

    def test_input_list_is_not_mutated(self):
        history = self._history(2)
        snapshot = json.dumps(history, sort_keys=True)
        self.engine.compact_messages(history, emergency=True, target_tokens=100)
        self.assertEqual(json.dumps(history, sort_keys=True), snapshot)

    def test_emergency_drops_oldest_whole_groups_and_stays_balanced(self):
        history = self._history(groups=8, size=300)
        result = self.engine.compact_messages(history, emergency=True, target_tokens=1500)
        assert_balanced(result.messages)
        self.assertEqual(result.messages[0], history[0])
        self.assertEqual(result.messages[1], history[1])
        self.assertEqual(result.messages[-3:], self.engine.compact_messages(history, emergency=True).messages[-3:])
        self.assertLessEqual(sum(estimate_tokens(m["content"]) for m in result.messages), 1500)
        self.assertGreater(result.dropped_groups, 0)
        card = result.messages[2]
        self.assertEqual(card["role"], "user")
        self.assertIn("COMPACTED", card["content"])
        # newest group survives intact (call ids of the last step still present)
        self.assertEqual(result.messages[-1]["tool_call_id"], "c7b")

    def test_dropped_groups_are_recoverable_from_ccr(self):
        history = self._history(groups=6, size=300)
        result = self.engine.compact_messages(history, emergency=True, target_tokens=1200)
        self.assertGreater(result.dropped_groups, 0)
        sha = result.ccr_sha256
        restored = json.loads(self.store.get(sha))
        self.assertEqual(len(restored), result.dropped_messages)
        self.assertEqual(restored[0]["content"], "step 0")
        self.assertIn(sha, result.messages[2]["content"])

    def test_emergency_prunes_below_normal_threshold(self):
        history = self._history(groups=1, size=100)  # ~1.2k tokens per tool msg: under 2000
        normal = self.engine.compact_messages(history)
        emergency = self.engine.compact_messages(history, emergency=True)
        total = lambda r: sum(estimate_tokens(m["content"]) for m in r.messages)  # noqa: E731
        self.assertLess(total(emergency), total(normal))


class TestOverflowDetection(unittest.TestCase):
    def test_detects_llama_cpp_and_openai_style_overflow(self):
        self.assertTrue(is_context_overflow({"error": "HTTP error from LLM endpoint", "code": 400,
                                             "body_snippet": '{"error":{"type":"exceed_context_size_error","message":"the request exceeds the available context size"}}'}))
        self.assertTrue(is_context_overflow({"code": 400, "body_snippet": "This model's maximum context length is 8192 tokens"}))
        self.assertTrue(is_context_overflow({"code": 413, "body_snippet": ""}))

    def test_other_errors_are_not_overflow(self):
        self.assertFalse(is_context_overflow({"code": 400, "body_snippet": "tools not supported by this model"}))
        self.assertFalse(is_context_overflow({"code": 500, "body_snippet": "context"}))
        self.assertFalse(is_context_overflow({"error": "Unreachable LLM endpoint"}))
        self.assertFalse(is_context_overflow(None))


if __name__ == "__main__":
    unittest.main()
