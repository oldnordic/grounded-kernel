"""Fail-first test for detect_prose_code_block (run-5 evidence: worker emitted
Rust in markdown fences instead of k.write — nothing was written to disk)."""
import unittest

from grounded_kernel.detectors import detect_prose_code_block, run_detectors


class TestProseCodeBlock(unittest.TestCase):
    def test_rust_block_without_write_fires(self):
        text = "<thought>Now I create the file:</thought>\n```rust\nuse serde::Serialize;\n\n#[derive(Serialize)]\npub struct A {\n    pub x: i32,\n}\n```"
        hit = detect_prose_code_block(text)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rule_id"], "prose-code-block")

    def test_rust_block_with_kwrite_is_clean(self):
        text = "```python\nk.write('src/a.rs', '...')\n```\n```rust\nstruct A {\n    pub x: i32,\n    pub y: i32,\n    pub z: i32,\n}\n```"
        self.assertIsNone(detect_prose_code_block(text))

    def test_short_snippet_does_not_fire(self):
        text = "The syntax is ```rust\nlet x = 1;\n``` inline."
        self.assertIsNone(detect_prose_code_block(text))

    def test_registered_in_run_detectors(self):
        text = "```rust\nfn main() {\n    let a = 1;\n    let b = 2;\n    let c = 3;\n}\n```"
        self.assertIsNotNone(run_detectors(text))


if __name__ == "__main__":
    unittest.main()
