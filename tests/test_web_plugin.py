"""Tests for GKH Web Plugin (search, fetch).

Covers:
- DuckDuckGo HTML search parsing (top 5 results with title, url, snippet)
- Readable HTML text extraction (filtering scripts, styles, nav, footer)
- Scheme rejection (only http/https allowed)
- Budget truncation
- Honest unavailability on network failures, non-200 status, or empty extractions
- Live smoke test reporting real data or honest UNAVAILABLE if offline
"""

import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from grounded_kernel.kernel import Kernel
from grounded_kernel.plugins.web import _DuckDuckGoHTMLParser, _HTMLTextExtractor


SAMPLE_DDG_HTML = """
<!DOCTYPE html>
<html>
<body>
<div class="result results_links results_links_deep web-result">
  <div class="links_main links_deep result__body">
    <h2 class="result__title">
      <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage1&rut=...">First Example Result</a>
    </h2>
    <a class="result__snippet" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage1">This is the snippet for the first result explaining concepts.</a>
  </div>
</div>
<div class="result results_links results_links_deep web-result">
  <div class="links_main links_deep result__body">
    <h2 class="result__title">
      <a class="result__a" href="https://example.org/page2">Second Result Title</a>
    </h2>
    <a class="result__snippet" href="https://example.org/page2">Snippet describing the second website and tools.</a>
  </div>
</div>
</body>
</html>
"""

SAMPLE_PAGE_HTML = """
<!DOCTYPE html>
<html>
<head>
  <title>Test Page Title</title>
  <style>body { color: red; }</style>
  <script>console.log("secret script");</script>
</head>
<body>
  <nav><a href="/home">Home</a></nav>
  <header><h1>Header Banner</h1></header>
  <main>
    <h2>Main Article Heading</h2>
    <p>This is the first paragraph of the article with important facts.</p>
    <p>Here is another paragraph containing useful information.</p>
  </main>
  <footer><p>Copyright 2026</p></footer>
</body>
</html>
"""


class TestWebPlugin(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_path = self.root / "kernel.db"
        self.db_path.touch()
        self.atheneum_db = self.root / "atheneum.db"
        self.atheneum_db.touch()
        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.root),
            atheneum_db=self.atheneum_db,
            timeout=5,
            gate_timeout=5,
        )
        self.web = self.k.plugin("web")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_ddg_parser_extraction(self):
        parser = _DuckDuckGoHTMLParser()
        parser.feed(SAMPLE_DDG_HTML)
        results = parser.results
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "First Example Result")
        self.assertEqual(results[0]["url"], "https://example.com/page1")
        self.assertIn("snippet for the first result", results[0]["snippet"])

        self.assertEqual(results[1]["title"], "Second Result Title")
        self.assertEqual(results[1]["url"], "https://example.org/page2")

    def test_html_text_extractor(self):
        extractor = _HTMLTextExtractor()
        extractor.feed(SAMPLE_PAGE_HTML)
        clean = extractor.get_clean_text()
        self.assertEqual(extractor.title, "Test Page Title")
        self.assertNotIn("secret script", clean)
        self.assertNotIn("color: red", clean)
        self.assertNotIn("Copyright 2026", clean)
        self.assertIn("Main Article Heading", clean)
        self.assertIn("first paragraph of the article", clean)

    def test_search_mocked_success(self):
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (200, SAMPLE_DDG_HTML.encode("utf-8"), {}, None)
            res = self.web.search("python rust compiler", budget=400)
            self.assertTrue(res.payload.get("available"))
            self.assertEqual(res.payload.get("count"), 2)
            self.assertEqual(len(res.payload.get("results")), 2)
            self.assertEqual(res.payload["results"][0]["title"], "First Example Result")

    def test_search_mocked_empty_query(self):
        res = self.web.search("", budget=400)
        self.assertFalse(res.payload.get("available"))
        self.assertIn("empty", res.payload.get("reason"))

    def test_search_mocked_network_failure_honest_unavailability(self):
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (0, b"", {}, "Connection refused")
            res = self.web.search("test query", budget=400)
            self.assertFalse(res.payload.get("available"))
            self.assertIn("Connection refused", res.payload.get("reason"))

    def test_search_mocked_empty_results_honest_unavailability(self):
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (200, b"<html><body>No matches</body></html>", {}, None)
            res = self.web.search("query with zero results", budget=400)
            self.assertFalse(res.payload.get("available"))
            self.assertIn("zero search results", res.payload.get("reason"))

    def test_fetch_mocked_success(self):
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (200, SAMPLE_PAGE_HTML.encode("utf-8"), {"content-type": "text/html; charset=utf-8"}, None)
            res = self.web.fetch("https://example.com/article", budget=500)
            self.assertTrue(res.payload.get("available"))
            self.assertEqual(res.payload.get("title"), "Test Page Title")
            self.assertIn("Main Article Heading", res.payload.get("text"))

    def test_fetch_scheme_rejection(self):
        res = self.web.fetch("file:///etc/passwd", budget=500)
        self.assertFalse(res.payload.get("available"))
        self.assertIn("unsupported URL scheme", res.payload.get("reason"))

        res2 = self.web.fetch("ftp://ftp.example.com/file", budget=500)
        self.assertFalse(res2.payload.get("available"))

    def test_fetch_mocked_http_error_honest_unavailability(self):
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (404, b"Not Found", {}, "HTTP 404: Not Found")
            res = self.web.fetch("https://example.com/missing", budget=500)
            self.assertFalse(res.payload.get("available"))
            self.assertIn("404", res.payload.get("reason"))

    def test_fetch_mocked_budget_truncation(self):
        huge_html = "<html><body><p>" + ("long text sentence. " * 500) + "</p></body></html>"
        with patch("grounded_kernel.plugins.web._http_get") as mock_get:
            mock_get.return_value = (200, huge_html.encode("utf-8"), {}, None)
            res = self.web.fetch("https://example.com/large", budget=50)  # ~200 chars limit
            self.assertTrue(res.payload.get("available"))
            self.assertTrue(res.truncated or res.payload.get("truncated"))

    def test_live_smoke_search_and_fetch(self):
        """Live smoke test: tests real network call if available, reports honest UNAVAILABLE if offline."""
        # 1. Live Fetch
        fetch_res = self.web.fetch("https://example.com", budget=500)
        if fetch_res.payload.get("available"):
            self.assertIn("example", fetch_res.payload.get("url").lower())
            self.assertIsNotNone(fetch_res.payload.get("title"))
            self.assertTrue(len(fetch_res.payload.get("text", "")) > 0)
            print(f"\n[LIVE SMOKE FETCH] Status: OK, Title: {fetch_res.payload.get('title')}")
        else:
            print(f"\n[LIVE SMOKE FETCH] UNAVAILABLE (Offline/Sandbox network isolation): {fetch_res.payload.get('reason')}")

        # 2. Live Search
        search_res = self.web.search("python programming language", budget=500)
        if search_res.payload.get("available"):
            self.assertTrue(search_res.payload.get("count", 0) > 0)
            print(f"\n[LIVE SMOKE SEARCH] Status: OK, Found: {search_res.payload.get('count')} results")
        else:
            print(f"\n[LIVE SMOKE SEARCH] UNAVAILABLE (Offline/Sandbox network isolation): {search_res.payload.get('reason')}")


if __name__ == "__main__":
    unittest.main()
