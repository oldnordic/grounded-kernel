import unittest
import tempfile
from pathlib import Path
from grounded_kernel import connect
from grounded_kernel.driver import format_surgical_error_hint, normalize_verb_kwargs

class TestForgivenessLayer(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmpdir.name)
        self.k = connect(cwd=str(self.workspace))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_k_edit_whitespace_tolerance(self):
        sample_file = self.workspace / "sample.py"
        sample_file.write_text("def hello():\n    x = 1  \n    return x\n", encoding="utf-8")

        # Search block has no trailing whitespace on x = 1 line
        search_block = "def hello():\n    x = 1\n    return x"
        replace_block = "def hello():\n    x = 2\n    return x"

        resp = self.k.edit("sample.py", search=search_block, replace=replace_block)
        self.assertTrue(resp.payload.get("patched"), f"Edit failed: {resp.payload}")
        self.assertEqual(sample_file.read_text(encoding="utf-8"), "def hello():\n    x = 2\n    return x\n")

    def test_k_edit_fuzzy_anchor_hint_on_miss(self):
        sample_file = self.workspace / "sample.py"
        sample_file.write_text("line 1\nline 2\ntarget line to change\nline 4\n", encoding="utf-8")

        resp = self.k.edit("sample.py", search="nonexistent target", replace="new")
        self.assertFalse(resp.payload.get("patched"))
        self.assertIn("target string not found", resp.payload.get("error", "").lower())

    def test_kwarg_normalization(self):
        raw_kwargs = {"file": "src/main.rs", "start_line": 10, "end_line": 20}
        norm = normalize_verb_kwargs("read", raw_kwargs)
        self.assertEqual(norm.get("path"), "src/main.rs")
        self.assertEqual(norm.get("start"), 10)
        self.assertEqual(norm.get("end"), 20)

    def test_patch_schema_kwargs_survive_normalization(self):
        advertised = {"path": "a.py", "target": "x", "replacement": "y"}
        self.assertEqual(normalize_verb_kwargs("patch", advertised), advertised)
        self.assertEqual(
            normalize_verb_kwargs("patch", {"path": "a.py", "search": "x", "replace": "y"}), advertised
        )
        self.assertEqual(
            normalize_verb_kwargs("edit", {"path": "a.py", "target": "x", "replacement": "y"}),
            {"path": "a.py", "search": "x", "replace": "y"},
        )

    def test_surgical_error_hint_format(self):
        try:
            raise KeyError("missing_key_in_dict")
        except Exception as e:
            hint = format_surgical_error_hint(e, context="k.edit('foo.py')")
            self.assertIn("[Surgical Hint]", hint)
            self.assertNotIn("Traceback (most recent call last)", hint)
            self.assertLess(len(hint.splitlines()), 4)

if __name__ == "__main__":
    unittest.main()
