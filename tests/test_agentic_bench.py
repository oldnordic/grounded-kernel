import sys
import unittest
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from scripts.agentic_bench import compute_metrics, stream_round


class TestComputeMetrics(unittest.TestCase):
    def test_no_tokens_is_zeroed(self):
        m = compute_metrics(1, t_start=100.0, token_times=[])
        self.assertEqual(m.ttft_s, 0.0)
        self.assertEqual(m.total_tokens, 0)
        self.assertEqual(m.decode_tok_s, 0.0)

    def test_single_token_has_ttft_but_no_decode_rate(self):
        # only TTFT applies; there's no decode span with just one token
        m = compute_metrics(1, t_start=100.0, token_times=[100.2])
        self.assertAlmostEqual(m.ttft_s, 0.2)
        self.assertEqual(m.total_tokens, 1)
        self.assertEqual(m.decode_tok_s, 0.0)
        self.assertAlmostEqual(m.latency_s, 0.2)

    def test_multi_token_decode_rate(self):
        # t_start=0, first token at 0.1s (TTFT), then 9 more tokens evenly
        # spaced over the next 0.9s -> decode rate == 10 tok/s over 9 tokens
        token_times = [0.1 + 0.1 * i for i in range(10)]
        m = compute_metrics(1, t_start=0.0, token_times=token_times)
        self.assertAlmostEqual(m.ttft_s, 0.1)
        self.assertEqual(m.total_tokens, 10)
        self.assertAlmostEqual(m.decode_tok_s, 10.0, places=3)
        self.assertAlmostEqual(m.latency_s, 1.0, places=3)


class TestStreamRoundStub(unittest.TestCase):
    def test_stub_sse_lines_parsed_into_metrics_and_text(self):
        # stub responder: canned SSE lines an OpenAI-compatible server would
        # emit, one delta.content chunk per line, terminated by [DONE]
        lines = [
            'data: {"choices":[{"delta":{"content":"Hel"}}]}',
            'data: {"choices":[{"delta":{"content":"lo"}}]}',
            'data: {"choices":[{"delta":{"content":"!"}}]}',
            "data: [DONE]",
        ]
        # fake clock: t_start, then one tick per token at +0.5s intervals
        ticks = iter([0.0, 0.5, 1.0, 1.5])
        clock = lambda: next(ticks)

        m = stream_round(1, lines, clock=clock)

        self.assertEqual(m.text, "Hello!")
        self.assertEqual(m.total_tokens, 3)
        self.assertAlmostEqual(m.ttft_s, 0.5)
        # 2 decode tokens over 1.0s span (0.5 -> 1.5) == 2.0 tok/s
        self.assertAlmostEqual(m.decode_tok_s, 2.0, places=3)

    def test_stub_ignores_non_data_and_empty_lines(self):
        lines = [
            "",
            ": comment",
            'data: {"choices":[{"delta":{"content":"x"}}]}',
            "data: [DONE]",
        ]
        ticks = iter([0.0, 1.0])
        clock = lambda: next(ticks)

        m = stream_round(1, lines, clock=clock)
        self.assertEqual(m.text, "x")
        self.assertEqual(m.total_tokens, 1)


if __name__ == "__main__":
    unittest.main()
