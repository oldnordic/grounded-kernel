# AGY Receipt: Mid-Episode Advisory Nudge for Gate/Test File Touches

## 1. sha256sum of changed files

```bash
$ sha256sum src/grounded_kernel/driver.py src/grounded_kernel/evolution/supervisor.py tests/test_driver.py
0a5ed1faca316d7cf9a9cd7443aebe9b427f9ff0dcc365a5e8cd59f651e85ce8  src/grounded_kernel/driver.py
61dc150a48550e850c210ef82e6d3bd9571b6a4780cfca69821dcc3084a9db0a  src/grounded_kernel/evolution/supervisor.py
a7c31802434560a85863a18ed9a5eca2f5fb6355275a76b3d8c268b9a8d482a4  tests/test_driver.py
```

## 2. Fail-First Test Execution Output

Before implementing `GateFileTouchReminder` in `src/grounded_kernel/driver.py`, running `tests/test_driver.py` failed with an `ImportError`:

```
$ PYTHONPATH=src python3 -m unittest tests/test_driver.py
E
======================================================================
ERROR: test_driver (unittest.loader._FailedTest.test_driver)
----------------------------------------------------------------------
ImportError: Failed to import test module: test_driver
Traceback (most recent call last):
  File "/usr/lib/python3.14/unittest/loader.py", line 141, in loadTestsFromName
    module = __import__(module_name)
  File "/home/feanor/orca/workspaces/grounded-kernel/add-gate-file-touch-nudge/tests/test_driver.py", line 10, in <module>
    from grounded_kernel.driver import GateFileTouchReminder, RepeatToolReminder, run_agent_loop
ImportError: cannot import name 'GateFileTouchReminder' from 'grounded_kernel.driver' (/home/feanor/orca/workspaces/grounded-kernel/add-gate-file-touch-nudge/src/grounded_kernel/driver.py)


----------------------------------------------------------------------
Ran 1 test in 0.000s

FAILED (errors=1)
```

## 3. Post-Fix Test Execution Output

After implementing `GateFileTouchReminder` and `is_test_or_gate_path`, running both `tests/test_driver.py` and `tests/test_gate_protection.py`:

```
$ PYTHONPATH=src python3 -m unittest tests/test_driver.py tests/test_gate_protection.py
----------------------------------------
Exception occurred during processing of request from ('127.0.0.1', 37226)
Traceback (most recent call last):
  File "/usr/lib/python3.14/socketserver.py", line 318, in _handle_request_noblock
    self.process_request(request, client_address)
    ~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/lib/python3.14/socketserver.py", line 349, in process_request
    self.finish_request(request, client_address)
    ~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/lib/python3.14/socketserver.py", line 362, in finish_request
    self.RequestHandlerClass(request, client_address, self)
    ~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/lib/python3.14/socketserver.py", line 766, in __init__
    self.handle()
    ~~~~~~~~~~~^^
  File "/usr/lib/python3.14/http/server.py", line 500, in handle
    self.handle_one_request()
    ~~~~~~~~~~~~~~~~~~~~~~~^^
  File "/usr/lib/python3.14/http/server.py", line 488, in handle_one_request
    method()
    ~~~~~~^^
  File "/home/feanor/orca/workspaces/grounded-kernel/add-gate-file-touch-nudge/tests/test_driver.py", line 36, in do_POST
    elif "test_exhaust" in last_msg or (len(messages) < 6 and "test_exhaust" in messages[1]["content"]):
                                                                                ~~~~~~~~^^^
IndexError: list index out of range
----------------------------------------
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
k.investigate("anything")...
[08:51:43] [Driver Turn 0] Sandbox result: {
  "symbol": "anything",
  "found": false,
  "error": "magellan find failed",
  "stderr_tail": "Error: DB_COMPAT: not a sqlite database: /tmp/tmpz5a3pmmj/dummy...
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 1] Executing code block:
DONE...
[08:51:43] [Driver Turn 1] Sandbox exception: Execution failed: NameError: name 'DONE' is not defined
Guidance: Do not execute raw 'import' or top-level 'def' in this Python block. To run shell/python scripts in workspace, use k.exec('python3 -c "..."'). To patch files, use k.patch('path', target='...', replacement='...').
[08:51:43] [Driver Turn 1] DONE claim rejected: message also contained an executable code block.
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
print('hello')...
[08:51:43] [Driver Turn 0] Sandbox result: hello
...
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 1] Duplicate of turn 0's code block, rejected:
print('hello')...
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
k.write('marker.txt', 'executed')...
[08:51:43] [Driver Turn 0] Sandbox result: {
  "path": "marker.txt",
  "written": true,
  "bytes": 8,
  "lines": 1
}...
[08:51:43] [Driver Turn 0] DONE claim rejected: message also contained an executable code block.
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
DONE...
[08:51:43] [Driver Turn 0] Sandbox exception: Execution failed: NameError: name 'DONE' is not defined
Guidance: Do not execute raw 'import' or top-level 'def' in this Python block. To run shell/python scripts in workspace, use k.exec('python3 -c "..."'). To patch files, use k.patch('path', target='...', replacement='...').
[08:51:43] [Driver Turn 0] DONE claim rejected: message also contained an executable code block.
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
def my_fix(x):
    return x + 1...
[08:51:43] [Driver Turn 0] Sandbox exception: Execution failed: ValueError: You defined 'my_fix' locally in the Python sandbox namespace, which did NOT modify any files in the workspace repository. To apply your fix to the codebase, you MUST call `k.patch(path, target='<original code>', replacement='<your fix>')` or `k.write(path, content)`.
127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 1] Executing code block:
DONE...
[08:51:43] [Driver Turn 1] Sandbox exception: Execution failed: NameError: name 'DONE' is not defined
Guidance: Do not execute raw 'import' or top-level 'def' in this Python block. To run shell/python scripts in workspace, use k.exec('python3 -c "..."'). To patch files, use k.patch('path', target='...', replacement='...').
[08:51:43] [Driver Turn 1] DONE claim rejected: message also contained an executable code block.
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
[08:51:43] [Driver Turn 0] Executing code block:
import subprocess
subprocess.run('ls', shell=True)...
.127.0.0.1 - - [27/Aug/2026 08:51:43] "POST /chat/completions HTTP/1.1" 200 -
..............
----------------------------------------------------------------------
Ran 24 tests in 0.876s

OK
```

## 4. Full git diff

```diff
diff --git a/src/grounded_kernel/driver.py b/src/grounded_kernel/driver.py
index 455ecb1e7f..0a5ed1faca 100644
--- a/src/grounded_kernel/driver.py
+++ b/src/grounded_kernel/driver.py
@@ -583,6 +583,79 @@ class RepeatToolReminder:
         return None
 
 
+def is_test_or_gate_path(path: str) -> bool:
+    """True when path matches test or gate file patterns.
+
+    Shared predicate used by both diff_touches_gate_files (post-hoc)
+    and GateFileTouchReminder (mid-episode advisory nudge).
+    """
+    if not path:
+        return False
+    p = path.lstrip("/")
+    name = p.rsplit("/", 1)[-1]
+    segs = p.split("/")
+    return any(
+        s in ("tests", "test", "gates")
+        or s.startswith("test_")
+        or name.endswith("_test.py")
+        or name.endswith("_test.rs")
+        for s in segs
+    )
+
+
+_is_test_or_gate_path = is_test_or_gate_path
+
+
+class GateFileTouchReminder:
+    """Advisory gate/test file touch detector.
+
+    Warns immediately when a k.patch(...) or k.write(...) call targets a
+    test or gate file. Post-hoc gate refusal (diff_touches_gate_files)
+    discards the entire episode at the end; this mid-episode advisory gives
+    the model an opportunity to self-correct within the same generation.
+    """
+
+    def observe(self, tree: ast.AST) -> str | None:
+        touched_paths: list[str] = []
+        for node in ast.walk(tree):
+            if isinstance(node, ast.Call):
+                if (
+                    isinstance(node.func, ast.Attribute)
+                    and isinstance(node.func.value, ast.Name)
+                    and node.func.value.id == "k"
+                ):
+                    verb = node.func.attr
+                    if verb in ("patch", "write"):
+                        path = None
+                        if node.args:
+                            try:
+                                path = ast.literal_eval(node.args[0])
+                            except Exception:
+                                pass
+                        elif node.keywords:
+                            for kw in node.keywords:
+                                if kw.arg == "path":
+                                    try:
+                                        path = ast.literal_eval(kw.value)
+                                    except Exception:
+                                        pass
+                                    break
+                        if isinstance(path, str) and is_test_or_gate_path(path):
+                            touched_paths.append(path)
+
+        if not touched_paths:
+            return None
+
+        notices = []
+        for p in dict.fromkeys(touched_paths):
+            notices.append(
+                f"\n\n[GATE FILE TOUCH WARNING]: You targeted test/gate file `{p}` with `k.patch()`/`k.write()`. "
+                f"Modifying or deleting test/gate files is strictly forbidden and will cause this episode to be refused at verification. "
+                f"Construct your fix by modifying implementation files only, without touching `{p}`."
+            )
+        return "".join(notices)
+
+
 def run_agent_loop(
     k,
     task_statement: str,
@@ -608,6 +681,7 @@ def run_agent_loop(
         max_tokens = int(os.environ.get("GKH_LLM_MAX_TOKENS", "2048"))
     pager = ContextPager(k)
     repeat_reminder = RepeatToolReminder()
+    gate_touch_reminder = GateFileTouchReminder()
     loop_start_time = time.time()
 
     # Determine tool calling mode
@@ -1031,6 +1105,9 @@ def run_agent_loop(
             repeat_notice = repeat_reminder.observe(tree)
             if repeat_notice:
                 res_str += repeat_notice
+            gate_touch_notice = gate_touch_reminder.observe(tree)
+            if gate_touch_notice:
+                res_str += gate_touch_notice
 
             has_patched = any("k.patch(" in m.get("content", "") for m in messages if m.get("role") == "assistant")
             if not has_patched and turn >= 3:
diff --git a/src/grounded_kernel/evolution/supervisor.py b/src/grounded_kernel/evolution/supervisor.py
index 1347f18f68..811c959c8c 100644
--- a/src/grounded_kernel/evolution/supervisor.py
+++ b/src/grounded_kernel/evolution/supervisor.py
@@ -14,7 +14,7 @@ import time
 from pathlib import Path
 from typing import Any, Callable, Optional
 
-from grounded_kernel.driver import run_agent_loop
+from grounded_kernel.driver import is_test_or_gate_path, run_agent_loop
 from grounded_kernel.events import RecallEvent
 from grounded_kernel.kernel import Kernel
 from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView, append_results_tsv
@@ -77,8 +77,7 @@ def diff_touches_gate_files(diff: str, verify_cmd: str) -> bool:
         for raw in line.split()[2:]:  # a/<path> b/<path>
             p = raw.lstrip("ab/")
             name = p.rsplit("/", 1)[-1]
-            segs = p.split("/")
-            if any(s in ("tests", "test", "gates") or s.startswith("test_") or name.endswith("_test.py") or name.endswith("_test.rs") for s in segs):
+            if is_test_or_gate_path(p):
                 return True
             if p in cmd_tokens or name in cmd_tokens:
                 return True
diff --git a/tests/test_driver.py b/tests/test_driver.py
index 5d0b2d3a59..c3a654e311 100644
--- a/tests/test_driver.py
+++ b/tests/test_driver.py
@@ -7,7 +7,7 @@ import tempfile
 from pathlib import Path
 from http.server import BaseHTTPRequestHandler, HTTPServer
 from grounded_kernel.kernel import Kernel
-from grounded_kernel.driver import RepeatToolReminder, run_agent_loop
+from grounded_kernel.driver import GateFileTouchReminder, RepeatToolReminder, run_agent_loop
 
 class DriverFixtureHandler(BaseHTTPRequestHandler):
     last_request = None
@@ -271,3 +271,43 @@ class TestRepeatToolReminder(unittest.TestCase):
         notice = reminder.observe(ast.parse('k.read("a")\nk.investigate("sym")\nk.verify()'))
         self.assertIsNone(notice)
 
+
+class TestGateFileTouchReminder(unittest.TestCase):
+    """Advisory gate/test file touch detector must warn on k.patch/k.write to test/gate files."""
+
+    def test_patch_test_file_triggers_warning(self):
+        reminder = GateFileTouchReminder()
+        tree = ast.parse('k.patch("tests/foo_test.py", target="foo", replacement="bar")')
+        notice = reminder.observe(tree)
+        self.assertIsNotNone(notice, "k.patch touching tests/foo_test.py did not trigger gate touch warning")
+        self.assertIn("GATE FILE TOUCH WARNING", notice)
+        self.assertIn("tests/foo_test.py", notice)
+
+    def test_write_source_file_does_not_trigger_warning(self):
+        reminder = GateFileTouchReminder()
+        tree = ast.parse('k.write("src/lib.rs", "pub fn hello() {}")')
+        notice = reminder.observe(tree)
+        self.assertIsNone(notice, "k.write to src/lib.rs falsely triggered gate touch warning")
+
+    def test_write_test_file_with_keyword_arg_triggers_warning(self):
+        reminder = GateFileTouchReminder()
+        tree = ast.parse('k.write(path="tests/test_pipeline.py", content="# new test")')
+        notice = reminder.observe(tree)
+        self.assertIsNotNone(notice, "k.write with path keyword touching test file did not trigger warning")
+        self.assertIn("GATE FILE TOUCH WARNING", notice)
+        self.assertIn("tests/test_pipeline.py", notice)
+
+    def test_gate_command_script_name_without_test_patterns_is_out_of_scope(self):
+        reminder = GateFileTouchReminder()
+        tree = ast.parse('k.patch("scripts/fitness_gate.sh", target="old", replacement="new")')
+        notice = reminder.observe(tree)
+        self.assertIsNone(notice, "mid-episode observer without verify_cmd should not match non-test path")
+
+    def test_multiple_calls_with_gate_file_triggers_warning(self):
+        reminder = GateFileTouchReminder()
+        tree = ast.parse('k.read("src/lib.rs")\nk.patch("tests/test_foo.rs", target="x", replacement="y")')
+        notice = reminder.observe(tree)
+        self.assertIsNotNone(notice, "k.patch after k.read in multi-call block did not trigger warning")
+        self.assertIn("tests/test_foo.rs", notice)
+```
