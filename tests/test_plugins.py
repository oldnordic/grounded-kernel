"""Real end-to-end tests for the plugin layer.

No mocks: the atheneum plugin drives the real atheneum CLI against the real
DB; the envoy degradation test points at a port where nothing listens; the
quarantine tests load real plugin modules written to a temp dir.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from grounded_kernel import Response, UnknownVerbError, connect

# HOME-relative so the paths follow whatever HOME the runner uses; the
# connect() project-name resolution is rooted at Path.home()/".magellan".
MAGELLAN_DB = Path.home() / ".magellan" / "magellan" / "magellan.db"
ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"
REPO_ROOT = Path(__file__).resolve().parent.parent

needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists(), f"unified magellan DB missing at {MAGELLAN_DB}"
)
needs_atheneum_db = unittest.skipUnless(
    ATHENEUM_DB.exists() and shutil.which("atheneum"),
    f"atheneum DB missing at {ATHENEUM_DB} or atheneum CLI not on PATH"
)

MEMORIA_BRIDGE = Path("/home/feanor/Projects/memoria/target/release/phase35_bridge")
needs_memoria_bridge = unittest.skipUnless(
    MEMORIA_BRIDGE.exists(), f"memoria bridge binary missing at {MEMORIA_BRIDGE}"
)


def _kernel() -> "object":
    # cwd must be a real checkout that exists on every runner; the kernels
    # here never grep cwd content, they only need a valid working directory.
    return connect("magellan", cwd=str(REPO_ROOT))


def _free_port() -> int:
    """A port nothing is listening on right now (bind, read, close)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


BROKEN_PLUGIN = textwrap.dedent(
    '''
    def manifest():
        return {"name": "broken", "purpose": "deliberately broken test plugin"}

    VERBS = {
        "explode": "explode() — raises RuntimeError",
        "malformed": "malformed() — returns a plain dict, not a Response",
    }

    CALLS = {"explode": 0, "malformed": 0}

    def explode(ctx, budget=400):
        CALLS["explode"] += 1
        raise RuntimeError("boom by design")

    def malformed(ctx, budget=400):
        CALLS["malformed"] += 1
        return {"not": "a response"}
    '''
)

GOOD_PLUGIN = textwrap.dedent(
    '''
    def manifest():
        return {"name": "good", "purpose": "minimal honest test plugin"}

    VERBS = {"ping": "ping() — a Response through ctx.respond with a real receipt"}

    def ping(ctx, budget=400):
        receipts = []
        ctx.run(["git", "rev-parse", "HEAD"], receipts)
        return ctx.respond({"pong": True}, receipts, budget)
    '''
)

INVALID_PLUGIN = textwrap.dedent(
    '''
    def manifest():
        return {"name": "invalid", "purpose": "contract violation at load"}

    VERBS = {"ghost": "ghost() — advertised but no callable exists"}
    '''
)


@needs_magellan_db
class TestPluginLazyLoad(unittest.TestCase):
    def setUp(self):
        import grounded_kernel.plugins as plugins_pkg

        for mod in list(sys.modules):
            if mod.startswith("grounded_kernel.plugins."):
                del sys.modules[mod]
        # Purging sys.modules alone orphans the module objects still bound
        # as attributes on the parent package; `from ... import memoria`
        # would resolve to the orphan while patch() re-imports a fresh
        # module. Drop the stale attributes so both paths agree.
        for name, val in list(vars(plugins_pkg).items()):
            if getattr(val, "__name__", "").startswith("grounded_kernel.plugins."):
                delattr(plugins_pkg, name)

    def test_purge_leaves_no_orphaned_modules(self):
        # Regression for the sys.modules purge leaving stale plugin module
        # objects as attributes on the parent package: a later
        # `from grounded_kernel.plugins import memoria` resolved to the
        # orphaned object while patch("grounded_kernel.plugins.memoria._bridge")
        # re-imported and patched a fresh one, so the mock never took effect.
        import importlib

        import grounded_kernel.plugins as plugins_pkg

        importlib.import_module("grounded_kernel.plugins.memoria")
        self.setUp()  # a second purge must also clear the parent attribute
        stale = [
            name
            for name, val in vars(plugins_pkg).items()
            if getattr(val, "__name__", "").startswith("grounded_kernel.plugins.")
            and val.__name__ not in sys.modules
        ]
        self.assertEqual(stale, [])
        fresh = importlib.import_module("grounded_kernel.plugins.memoria")
        from grounded_kernel.plugins import memoria as via_from

        self.assertIs(fresh, via_from)

    def test_manifest_listed_before_any_load(self):
        k = _kernel()
        listing = k.plugins.listing()
        self.assertIn("atheneum", listing)
        self.assertIn("envoy", listing)
        self.assertIn("decision threads", listing["atheneum"])
        self.assertIn("coordination bus", listing["envoy"])
        # One line each, and nothing imported yet.
        self.assertNotIn("grounded_kernel.plugins.atheneum", sys.modules)
        self.assertNotIn("grounded_kernel.plugins.envoy", sys.modules)

    def test_verbs_work_after_first_invocation_loads_module(self):
        k = _kernel()
        handle = k.plugins.atheneum
        self.assertFalse(handle.loaded)
        self.assertNotIn("grounded_kernel.plugins.atheneum", sys.modules)
        verbs = handle.verbs  # property documented to force the load
        self.assertIn("thread", verbs)
        self.assertTrue(handle.loaded)
        self.assertIn("grounded_kernel.plugins.atheneum", sys.modules)

    def test_unknown_plugin_teaches(self):
        k = _kernel()
        with self.assertRaises(UnknownVerbError) as ctx:
            k.plugins.nosuchplugin
        self.assertIn("atheneum", str(ctx.exception))

    @needs_memoria_bridge
    def test_flat_verb_dispatches_to_its_owning_plugin_without_namespacing(self):
        # A model naturally tries k.calc(...) the same way it tries every
        # core verb flat; before this fix Kernel.__getattr__ never consulted
        # self.plugins at all, so every plugin verb was reachable only via
        # the namespaced k.plugins.memoria.calc(...) form.
        k = _kernel()
        self.assertNotIn("grounded_kernel.plugins.memoria", sys.modules)
        resp = k.calc("2+2", budget=400)
        self.assertTrue(resp.payload.get("certified"))
        self.assertEqual(resp.payload.get("answer"), "4")
        self.assertIn("grounded_kernel.plugins.memoria", sys.modules)

    def test_flat_dispatch_stays_lazy_for_unrelated_plugins(self):
        k = _kernel()
        k.calc("1+1", budget=400)
        self.assertNotIn("grounded_kernel.plugins.web", sys.modules)
        self.assertNotIn("grounded_kernel.plugins.envoy", sys.modules)

    def test_all_verbs_excludes_names_a_core_kernel_method_already_owns(self):
        # magellan.navigate/impact and llmgrep/web.search would silently
        # shadow (or be shadowed by) the real k.navigate/k.impact/k.search
        # core methods if advertised flat - they must stay namespaced-only.
        k = _kernel()
        flat = k.plugins.all_verbs()
        for shadowed in ("search", "navigate", "impact", "patch", "git_status", "ci", "map_repo"):
            self.assertNotIn(shadowed, flat, f"{shadowed!r} is a core verb; must not be flat-advertised")
        self.assertIn("calc", flat)
        self.assertIn("thread", flat)

    def test_unknown_flat_name_still_teaches_core_verbs(self):
        k = _kernel()
        with self.assertRaises(UnknownVerbError) as ctx:
            k.definitely_not_a_real_verb_anywhere()
        self.assertIn("Valid verbs:", str(ctx.exception))


@needs_magellan_db
@needs_atheneum_db
class TestAtheneumPlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=str(REPO_ROOT))

    def test_thread_returns_real_parsed_data_with_provenance(self):
        r = self.k.plugins.atheneum.thread("pathseeker", budget=1500)
        self.assertTrue(r["available"], r.payload)
        self.assertEqual(r.verb, "atheneum.thread")
        self.assertGreaterEqual(r["subgraph_count"], 1)
        entry = r["subgraphs"][0]["entry"]
        self.assertIn("id", entry)
        self.assertIn("name", entry)
        self.assertIn("kind", entry)
        self.assertIsInstance(r["subgraphs"][0]["entities"], list)
        self.assertIsInstance(r["subgraphs"][0]["edges"], list)
        # Provenance: one real atheneum CLI receipt with the thread argv.
        self.assertEqual(len(r.provenance.commands), 1)
        cmd = r.provenance.commands[0]
        self.assertEqual(cmd.argv[0], "atheneum")
        self.assertIn("thread", cmd.argv)
        self.assertEqual(cmd.returncode, 0)
        self.assertEqual(r.provenance.dbs["atheneum"], str(ATHENEUM_DB))

    def test_digest_returns_real_parsed_data(self):
        r = self.k.plugins.atheneum.digest(tokens=300, budget=1500)
        self.assertTrue(r["available"], r.payload)
        self.assertIn("open_tasks", r.payload)
        self.assertIn("sessions", r.payload)
        self.assertIn("thread_anchors", r.payload)
        self.assertTrue(r["sessions"], "expected real session rows in digest")
        s = r["sessions"][0]
        self.assertIn("short_id", s)
        self.assertIn("started_at", s)
        cmd = r.provenance.commands[0]
        self.assertIn("session-digest", cmd.argv)

    def test_tasks_returns_typed_rows(self):
        r = self.k.plugins.atheneum.tasks(status="DONE", budget=2000)
        self.assertTrue(r["available"], r.payload)
        self.assertGreater(r["count"], 0)
        for t in r["tasks"]:
            self.assertEqual(t["status"], "DONE")
            self.assertIn("id", t)
            self.assertIn("title", t)

    def test_task_done_marks_a_real_task_done(self):
        # Create a real throwaway task via the CLI, then complete it via
        # the plugin. Real mutation of the task kanban, by design.
        created = subprocess.run(
            ["atheneum", "task-create", str(ATHENEUM_DB),
             "gkh plugin test task (throwaway)",
             "created by test_plugins.py; marked done by the same test",
             "--project", "grounded-kernel"],
            capture_output=True, text=True, check=True,
        )
        task_id = json.loads(created.stdout)["task_id"]
        r = self.k.plugins.atheneum.task_done(task_id)
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["done"])
        self.assertEqual(r["status"], "DONE")
        self.assertEqual(r["task_id"], task_id)
        self.assertIn("task-done", r.provenance.commands[0].argv)

    def test_plugin_payloads_pass_through_budget_enforcement(self):
        full = self.k.plugins.atheneum.tasks(budget=100_000)
        tiny = self.k.plugins.atheneum.tasks(budget=50)
        self.assertFalse(full.truncated)
        self.assertTrue(tiny.truncated)
        self.assertTrue(tiny.payload["truncated"])
        self.assertIn("truncation_note", tiny.payload)


@needs_magellan_db
class TestEnvoyDegraded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=str(REPO_ROOT))
        cls.dead_addr = f"http://127.0.0.1:{_free_port()}"

    def test_plugin_loads_fine_and_agents_reports_unreachable(self):
        handle = self.k.plugin("envoy", addr=self.dead_addr)
        self.assertEqual(handle.manifest["name"], "envoy")
        r = handle.agents()
        self.assertFalse(r["available"])
        self.assertIn("unreachable", r["error"])
        self.assertIn(self.dead_addr, r["error"])
        # The exact connection error is preserved in provenance.
        self.assertEqual(len(r.provenance.commands), 1)
        cmd = r.provenance.commands[0]
        self.assertEqual(cmd.argv[0], "curl")
        self.assertNotEqual(cmd.returncode, 0)
        self.assertTrue(cmd.stderr.strip())
        # Degraded is NOT quarantine: the plugin behaved honestly.
        self.assertFalse(handle.quarantined)

    def test_send_message_and_heartbeat_degrade_honestly_too(self):
        handle = self.k.plugin("envoy", addr=self.dead_addr)
        sent = handle.send_message("someone", "hello")
        self.assertFalse(sent["available"])
        self.assertIn("unreachable", sent["error"])
        self.assertNotIn("sent", sent.payload)  # no fake success field
        hb = handle.heartbeat()
        self.assertFalse(hb["available"])
        self.assertIn("unreachable", hb["error"])
        self.assertFalse(handle.quarantined)


@needs_magellan_db
class TestQuarantine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        sys.path.insert(0, self.tmp.name)
        self.addCleanup(lambda: sys.path.remove(self.tmp.name))
        for mod in ("broken_plugin", "good_plugin", "invalid_plugin"):
            sys.modules.pop(mod, None)
        (Path(self.tmp.name) / "broken_plugin.py").write_text(BROKEN_PLUGIN)
        (Path(self.tmp.name) / "good_plugin.py").write_text(GOOD_PLUGIN)
        (Path(self.tmp.name) / "invalid_plugin.py").write_text(INVALID_PLUGIN)
        self.k = _kernel()

    def test_raising_verb_quarantines_and_stays_quarantined(self):
        self.k.plugins.register("broken", "broken_plugin", "broken test plugin")
        handle = self.k.plugins.broken
        first = handle.explode()
        self.assertTrue(first["quarantined"])
        self.assertIn("RuntimeError", first["original_failure"])
        self.assertIn("boom by design", first["original_failure"])
        self.assertTrue(handle.quarantined)
        # Subsequent calls return the same honest error without re-invoking.
        second = handle.explode()
        self.assertTrue(second["quarantined"])
        self.assertIn("boom by design", second["original_failure"])
        import broken_plugin

        self.assertEqual(broken_plugin.CALLS["explode"], 1)
        # The listing advertises the quarantine instead of hiding it.
        self.assertIn("QUARANTINED", self.k.plugins.listing()["broken"])

    def test_plugin_cannot_emit_provenance_less_response(self):
        # Structural guard, same style as core: a verb result that did not
        # flow through respond()/make_response never reaches the caller.
        self.k.plugins.register("broken", "broken_plugin", "broken test plugin")
        handle = self.k.plugins.broken
        r = handle.malformed()
        self.assertIsInstance(r, Response)  # the caller only ever sees Response
        self.assertTrue(r["quarantined"])
        self.assertIn("not a Response", r["original_failure"])
        self.assertTrue(handle.quarantined)

    def test_contract_violation_at_load_quarantines(self):
        self.k.plugins.register("invalid", "invalid_plugin", "invalid test plugin")
        handle = self.k.plugins.invalid
        r = handle.ghost()
        self.assertTrue(r["quarantined"])
        self.assertIn("contract violation at load", r["original_failure"])

    def test_good_plugin_flows_through_full_machinery(self):
        self.k.plugins.register("good", "good_plugin", "honest test plugin")
        handle = self.k.plugins.good
        r = handle.ping()
        self.assertTrue(r["pong"])
        self.assertEqual(r.verb, "good.ping")
        self.assertEqual(len(r.provenance.commands), 1)
        self.assertEqual(r.provenance.commands[0].argv[0], "git")
        self.assertGreater(r.token_estimate, 0)
        self.assertFalse(handle.quarantined)

    def test_unknown_verb_on_plugin_teaches(self):
        self.k.plugins.register("good", "good_plugin", "honest test plugin")
        with self.assertRaises(UnknownVerbError) as ctx:
            self.k.plugins.good.pong()
        self.assertIn("ping", str(ctx.exception))

    def test_kernel_list_and_register_plugin_verbs(self):
        r_list = self.k.list_plugins()
        self.assertIn("plugins", r_list.payload)
        self.assertEqual(r_list.verb, "list_plugins")

        r_reg = self.k.register_plugin("good_direct", "good_plugin", "honest test plugin direct")
        self.assertTrue(r_reg["registered"])
        self.assertEqual(r_reg.verb, "register_plugin")

        r_list2 = self.k.list_plugins()
        self.assertIn("good_direct", r_list2.payload["plugins"])

        handle = self.k.plugin("good_direct")
        r_ping = handle.ping()
        self.assertTrue(r_ping["pong"])

    def test_register_plugin_code_live(self):
        dynamic_code = textwrap.dedent(
            '''
            def manifest():
                return {"name": "dynamic_calc", "purpose": "dynamic math calculator"}

            VERBS = {"calc_add": "calc_add(a, b) — add two numbers"}

            def calc_add(ctx, a: int, b: int, budget: int = 400):
                receipts = []
                ctx.run(["echo", str(a + b)], receipts)
                return ctx.respond({"sum": a + b}, receipts, budget)
            '''
        )
        r_reg = self.k.register_plugin_code("dynamic_calc", dynamic_code, "dynamic calculator")
        self.assertEqual(r_reg.verb, "register_plugin_code")
        self.assertEqual(r_reg["status"], "registered")

        # Invoke dynamically registered plugin
        handle = self.k.plugin("dynamic_calc")
        r_add = handle.calc_add(15, 27)
        self.assertEqual(r_add.verb, "dynamic_calc.calc_add")
        self.assertEqual(r_add["sum"], 42)
        self.assertEqual(len(r_add.provenance.commands), 1)

    def test_load_persisted_plugins(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            p1 = Path(tmp_dir) / "tool_a.py"
            p1.write_text(GOOD_PLUGIN, encoding="utf-8")

    def test_compose_plugin_multi_tool(self):
        # Compose a multi-tool composite plugin
        composite_code = textwrap.dedent(
            '''
            def manifest():
                return {"name": "composite_diag", "purpose": "composite diagnostic tool"}

            VERBS = {"diag": "diag(target) — run narrow diagnostics"}

            def diag(ctx, target: str = "status", budget: int = 400):
                receipts = []
                ctx.run(["git", "status", "-s"], receipts)
                return ctx.respond({"diag_target": target, "ok": True}, receipts, budget)
            '''
        )
        r_comp = self.k.compose_plugin(
            name="composite_diag",
            workflow_spec="Run composite diagnostics with git status",
            code=composite_code,
        )
        self.assertEqual(r_comp.verb, "compose_plugin")
        self.assertEqual(r_comp["verdict"], "ACCEPTED")
        self.assertTrue(r_comp["persisted"])

        # Test execution through kernel.plugins
        handle = self.k.plugin("composite_diag")
        r_run = handle.diag("repo_state")
        self.assertEqual(r_run.verb, "composite_diag.diag")
        self.assertEqual(r_run["diag_target"], "repo_state")
        self.assertTrue(r_run["ok"])


if __name__ == "__main__":
    unittest.main()



