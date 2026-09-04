import subprocess
import sys
import textwrap
import unittest


class TestSQLiteResourceHygiene(unittest.TestCase):
    def test_evolution_sqlite_paths_close_connections(self):
        code = r'''
import gc
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from grounded_kernel.evolution.export import export_campaign_training_data
from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.dream import MemoryDreamer
from grounded_kernel.context_graph import ContextGraph
from grounded_kernel.kernel import connect

unraisables = []
def hook(args):
    unraisables.append(str(args.exc_value))
sys.unraisablehook = hook

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    elog = EvolutionaryLog(root / "evolution.db")
    elog.add_organism(EpisodeOrganism(task_id="camp", iteration=1, status="failed", reflection="real failure"))
    elog.get_task_population("camp")
    elog.get_mistakes("camp")

    lstore = LogStore(root / "traces.db")
    lstore.insert_trace("s", "camp", 1, "pytest", stdout_sample="failed")
    lstore.search_traces("pytest")

    graph = ContextGraph(session_id="s")
    graph.open_thread("thread-1", "Archive lifecycle")
    graph.add_node("node-1", "receipt", "pytest", {"returncode": 0})
    context_archive = root / "context_archive.db"
    graph.close_thread("thread-1", "closed with evidence", archive_db_path=str(context_archive))
    graph.nodes.clear()
    graph.threads.clear()
    graph.inspect_node("node-1", archive_db_path=str(context_archive))
    graph.recall_thread("thread-1", archive_db_path=str(context_archive))

    export_campaign_training_data(
        campaign_id="camp",
        output_dir=root / "corpus",
        db_path=root / "evolution.db",
        terminal_status="UNRESOLVED",
    )

    archive = root / ".gkh" / "archive.db"
    archive.parent.mkdir(parents=True)
    conn = sqlite3.connect(archive)
    conn.execute("CREATE TABLE threads_archive (thread_id TEXT, session_id TEXT, title TEXT, status TEXT, summary TEXT, invariants TEXT, node_ids TEXT, created_at TEXT, closed_at TEXT)")
    conn.commit()
    conn.close()

    kernel = connect(None, cwd=str(root), atheneum_db=str(root / "atheneum.db"))
    MemoryDreamer.run_dream_pass(kernel, dry_run=True)

gc.collect()
if unraisables:
    raise SystemExit("\\n".join(unraisables))
'''
        result = subprocess.run(
            [sys.executable, "-W", "error::ResourceWarning", "-c", textwrap.dedent(code)],
            cwd=".",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
