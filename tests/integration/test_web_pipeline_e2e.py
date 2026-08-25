"""Integration test for Web Research capability inside GKH Pipeline.

Proves that Investigator phase or pipeline workers can invoke k.plugin("web").search
and k.plugin("web").fetch during investigation workflows.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.kernel import Kernel
from grounded_kernel.pipeline import HandoffManifest, run_investigator_phase


MOCK_DDG_SEARCH_HTML = """
<!DOCTYPE html>
<html><body>
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title"><a class="result__a" href="https://docs.python.org/3/library/math.html">Python Math Library</a></h2>
  <a class="result__snippet" href="https://docs.python.org/3/library/math.html">Reference documentation for arithmetic operations.</a>
</div>
</body></html>
"""

MOCK_DOCS_PAGE_HTML = """
<!DOCTYPE html>
<html>
<head><title>Python Math Documentation</title></head>
<body>
  <main>
    <h1>Math Functions</h1>
    <p>The prod function calculates product of elements.</p>
  </main>
</body>
</html>
"""


class TestWebPipelineE2E(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_path = self.root / "kernel.db"
        self.db_path.touch()
        self.ath_db = self.root / "atheneum.db"
        self.ath_db.touch()

        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.root),
            atheneum_db=self.ath_db,
            timeout=5,
            gate_timeout=5,
        )

        self.gate_file = self.root / "gate.sh"
        self.gate_file.write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
        self.gate_file.chmod(0o755)

        self.manifest = HandoffManifest(
            task_id="web_research_task",
            spec_path="spec.md",
            verify_cmd=str(self.gate_file),
            targets=["solution.py"],
            cwd=str(self.root),
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_investigator_web_research_flow(self):
        """Simulates investigator workflow doing online search and fetch before grounding."""
        # 1. Investigator performs web search for algorithm reference
        with patch("grounded_kernel.plugins.web._http_get") as mock_http:
            mock_http.side_effect = [
                (200, MOCK_DDG_SEARCH_HTML.encode("utf-8"), {}, None),
                (200, MOCK_DOCS_PAGE_HTML.encode("utf-8"), {"content-type": "text/html"}, None),
            ]

            # A. Search
            search_res = self.k.plugin("web").search("python math library documentation", budget=400)
            self.assertTrue(search_res.payload.get("available"))
            self.assertEqual(len(search_res.payload.get("results")), 1)
            target_url = search_res.payload["results"][0]["url"]

            # B. Fetch
            fetch_res = self.k.plugin("web").fetch(target_url, budget=500)
            self.assertTrue(fetch_res.payload.get("available"))
            self.assertEqual(fetch_res.payload.get("title"), "Python Math Documentation")
            self.assertIn("The prod function calculates product", fetch_res.payload.get("text"))

            # C. Run Investigator gate fail-first check
            manifest_out = run_investigator_phase(self.manifest)
            self.assertIsNotNone(manifest_out.fail_first_receipt)
            self.assertIn("FAIL-FIRST VERIFICATION RECEIPT", manifest_out.fail_first_receipt)


if __name__ == "__main__":
    unittest.main()
