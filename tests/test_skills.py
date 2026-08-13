"""Tests for the skills learning module."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from grounded_kernel import CommandReceipt, connect
from grounded_kernel.skills import _hash_receipt, _skill_key

ATHENEUM_DB = Path("/home/feanor/.atheneum/atheneum.db")
MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")

needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and MAGELLAN_DB.exists(), 
    f"atheneum DB or magellan DB missing"
)

class TestSkills(unittest.TestCase):
    def setUp(self):
        self.k = connect(str(MAGELLAN_DB) if MAGELLAN_DB.exists() else "magellan", cwd=".")

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_learn_skill_nonexistent_verb(self, mock_run):
        r = self.k.learn_skill(
            "test_skill",
            [{"verb": "not_a_real_verb", "args": {}}],
            []
        )
        self.assertIn("error", r.payload)
        self.assertIn("unknown kernel verb 'not_a_real_verb'", r.payload["error"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_newly_learned_skill_is_disabled(self, mock_run):
        mock_run.return_value = CommandReceipt(
            argv=("atheneum", "memory-store"), cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10
        )
        
        r = self.k.learn_skill(
            "test_skill",
            [{"verb": "investigate", "args": {"symbol": "foo"}}],
            []
        )
        self.assertTrue(r.payload.get("learned"))
        self.assertEqual(r.payload.get("status"), "disabled_until_verified")
        
        mock_run.return_value = CommandReceipt(
            argv=("atheneum", "memory-get"), cwd="/tmp", returncode=0, 
            stdout=json.dumps({"items": [{"data": {"content": json.dumps({"name": "test_skill", "status": "disabled_until_verified", "recipe": []})}}]}), 
            stderr="", started_at="", duration_ms=10
        )
        
        run_res = self.k.run_skill("test_skill")
        self.assertIn("error", run_res.payload)
        self.assertIn("refusing to run unverified skill", run_res.payload["error"])

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_verify_skill_fails(self, mock_run):
        skill_data = {
            "name": "test_fail",
            "status": "disabled_until_verified",
            "recipe": [{"verb": "investigate", "args": {"symbol": "fake_symbol"}}]
        }
        
        def fake_run(argv, *args, **kwargs):
            if argv[1] == "memory-get":
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, 
                    stdout=json.dumps({"items": [{"data": {"content": json.dumps(skill_data)}}]}), stderr="", started_at="", duration_ms=10)
            elif argv[1] == "memory-store":
                store_content = json.loads(argv[4])
                self.assertTrue(store_content.get("needs_revision"))
                self.assertEqual(store_content.get("status"), "disabled_until_verified")
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10)
            elif argv[0] == "magellan":
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=1, stdout="", stderr="error", started_at="", duration_ms=10)
            return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10)
        
        mock_run.side_effect = fake_run
        
        r = self.k.verify_skill("test_fail")
        self.assertFalse(r.payload.get("success"))
        self.assertTrue(r.payload.get("needs_revision"))

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_verify_skill_success(self, mock_run):
        skill_data = {
            "name": "test_pass",
            "status": "disabled_until_verified",
            "recipe": [{"verb": "review_changes", "args": {}}]
        }
        
        def fake_run(argv, *args, **kwargs):
            if argv[1] == "memory-get":
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, 
                    stdout=json.dumps({"items": [{"data": {"content": json.dumps(skill_data)}}]}), stderr="", started_at="", duration_ms=10)
            elif argv[1] == "memory-store":
                store_content = json.loads(argv[4])
                self.assertFalse(store_content.get("needs_revision", False))
                self.assertEqual(store_content.get("status"), "verified")
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10)
            elif argv[0] == "git" and argv[1] == "diff":
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="", stderr="", started_at="", duration_ms=10)
            elif argv[0] == "magellan":
                return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10)
            return CommandReceipt(argv=argv, cwd="/tmp", returncode=0, stdout="{}", stderr="", started_at="", duration_ms=10)
        
        mock_run.side_effect = fake_run
        
        r = self.k.verify_skill("test_pass")
        self.assertTrue(r.payload.get("success"))
        self.assertEqual(r.payload.get("status"), "verified")

    @patch("grounded_kernel.kernel.Kernel._run")
    def test_list_skills_labels_hypothesis(self, mock_run):
        list_output = {
            "items": [
                {"name": "skill_verified", "data": {"content": json.dumps({"name": "verified", "status": "verified"})}},
                {"name": "skill_unverified", "data": {"content": json.dumps({"name": "unverified", "status": "disabled_until_verified"})}}
            ]
        }
        mock_run.return_value = CommandReceipt(
            argv=("atheneum", "memory-list"), cwd="/tmp", returncode=0, 
            stdout=json.dumps(list_output), stderr="", started_at="", duration_ms=10
        )
        
        r = self.k.list_skills()
        self.assertEqual(r.payload.get("count"), 2)
        skills = r.payload.get("skills", [])
        verified_skill = next(s for s in skills if s["name"] == "verified")
        unverified_skill = next(s for s in skills if s["name"] == "unverified")
        
        self.assertFalse(verified_skill.get("hypothesis", False))
        self.assertTrue(unverified_skill.get("hypothesis"))

    def test_atheneum_unavailable_no_crash(self):
        old_db = self.k._atheneum_db
        try:
            self.k._atheneum_db = Path("/tmp/definitely_not_a_real_db_12345.db")
            r = self.k.list_skills()
            self.assertFalse(r.payload["available"])
            self.assertIn("atheneum unavailable", r.payload["error"])
        finally:
            self.k._atheneum_db = old_db


@needs_atheneum_db
class TestSkillsE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect(str(MAGELLAN_DB), cwd=".")
        import time
        cls.skill_name = f"test_e2e_skill_{int(time.time() * 1000)}"
        
    def test_e2e_flow(self):
        r1 = self.k.learn_skill(
            self.skill_name,
            [{"verb": "review_changes", "args": {}}],
            []
        )
        self.assertTrue(r1.payload.get("learned"))
        
        # Budget must clear the accumulated skills in the real DB; the default
        # 400 truncates the list once enough historical test skills exist.
        r2 = self.k.list_skills(budget=4000)
        self.assertTrue(r2.payload.get("available"))
        skill_entry = next((s for s in r2.payload["skills"] if s["name"] == self.skill_name), None)
        self.assertIsNotNone(skill_entry)
        self.assertTrue(skill_entry.get("hypothesis"))
        
        r3 = self.k.verify_skill(self.skill_name)
        self.assertTrue(r3.payload.get("success"))
        self.assertEqual(r3.payload.get("status"), "verified")
        
        r4 = self.k.list_skills(budget=4000)
        skill_entry = next((s for s in r4.payload["skills"] if s["name"] == self.skill_name), None)
        self.assertFalse(skill_entry.get("hypothesis", False))
        
        r5 = self.k.run_skill(self.skill_name)
        self.assertTrue(r5.payload.get("success"))

if __name__ == "__main__":
    unittest.main()
