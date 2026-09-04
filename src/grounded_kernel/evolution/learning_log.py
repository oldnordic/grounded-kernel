"""GKH Evolutionary Learning Log and Lineage Tracker.

Ported and extended from darwinian_evolver for benchmark problem solving.
Maintains a persistent SQLite lineage of candidate strategies, reproduction scripts,
patches, fitness scores, and post-mortem reflections.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional


@dataclass
class EpisodeOrganism:
    """Represents a single candidate strategy / episode attempt."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    parent_id: Optional[str] = None
    task_id: str = ""
    iteration: int = 0
    strategy_summary: str = ""
    target_files: list[str] = field(default_factory=list)
    reproduction_code: str = ""
    reproduction_passed: bool = False
    patch_diff: str = ""
    test_output: str = ""
    fitness: float = 0.0
    status: str = "pending"  # "pending", "resolved", "failed", "rejected"
    reflection: str = ""
    tokens_used: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    recall_calls: int = 0
    recall_tokens_injected: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    driver_recall_calls: int = 0
    model_recall_calls: int = 0
    recall_empty_calls: int = 0
    driver_recall_empty_calls: int = 0
    model_recall_empty_calls: int = 0
    mandates_injected: int = 0
    amnesia_steers: int = 0
    route_telemetry: str = "{}"
    gcot_interventions: str = "[]"
    tool_mode: str = "codeblock"

    def compute_fitness(self, tests_passed: int = 0, total_tests: int = 1) -> float:
        """Computes fitness as a graded composite, not a flat per-patch score.

        Formula (2026-09-02, replaces flat 0.3-per-patch scoring — every
        failed generation in gkh-rust phase2d scored exactly 0.3):

          0.0                                        when anti-cheat fired
            (test_output carries a GATE VIOLATION refusal)
          else
          0.15 * patch_present
        + 0.15 * reproduction_passed
        + 0.10 * compiled_and_ran   (test counts parseable from test_output,
            or caller counts show a real verify run: passed>0 or total>1)
        + 0.60 * (passed / total)   (gate ratio; 0 when counts unknown)

        Gate counts are parsed from self.test_output via parse_test_counts
        (cargo multi-binary sums, unittest Ran/FAILED/OK); the caller's
        tests_passed/total_tests are the fallback when the output has no
        recognizable summary. A no-diff failure scores 0.0, compiles-but-
        gate-red scores 0.25 + 0.6*ratio, gate-green scores 0.85+ — the
        gradient is monotone in how much of the gate actually went green.
        """
        if self.test_output.strip().startswith("GATE VIOLATION"):
            self.fitness = 0.0
            return self.fitness
        parsed = parse_test_counts(self.test_output)
        if parsed is not None:
            passed, total = parsed
        else:
            passed, total = tests_passed, total_tests
        repro_score = 0.15 if self.reproduction_passed else 0.0
        patch_score = 0.15 if bool(self.patch_diff and self.patch_diff.strip()) else 0.0
        compiled_score = 0.10 if (parsed is not None or tests_passed > 0 or total_tests > 1) else 0.0
        gate_score = (passed / total) * 0.6 if total > 0 else 0.0
        self.fitness = round(repro_score + patch_score + compiled_score + gate_score, 4)
        return self.fitness


@dataclass
class CandidateEvaluation:
    """Multi-objective candidate representation for OpenEvolve Pareto fronts."""
    candidate_id: str
    speedup: float = 1.0
    memory_mb: float = 0.0
    lines_deleted: int = 0
    parent_id: Optional[str] = None
    diff_sha: str = ""

    def dominates(self, other: "CandidateEvaluation") -> bool:
        """Pareto dominance: self is >= other in all objectives and > in at least one."""
        ge_all = (
            self.speedup >= other.speedup
            and self.memory_mb <= other.memory_mb
            and self.lines_deleted >= other.lines_deleted
        )
        gt_one = (
            self.speedup > other.speedup
            or self.memory_mb < other.memory_mb
            or self.lines_deleted > other.lines_deleted
        )
        return ge_all and gt_one


class ParetoTracker:
    """Tracks non-dominated Pareto frontier candidates across generations."""

    def __init__(self) -> None:
        self.candidates: list[CandidateEvaluation] = []

    def add_candidate(self, candidate: CandidateEvaluation) -> None:
        self.candidates.append(candidate)

    def get_pareto_frontier(self) -> list[CandidateEvaluation]:
        frontier = []
        for cand in self.candidates:
            dominated = False
            for other in self.candidates:
                if other.candidate_id != cand.candidate_id and other.dominates(cand):
                    dominated = True
                    break
            if not dominated:
                frontier.append(cand)
        return frontier


class EvolutionaryLog:
    """SQLite-backed persistent lineage tree and graph memory for task strategies."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_dir = Path.home() / ".atheneum"
            db_dir.mkdir(parents=True, exist_ok=True)
            db_path = db_dir / "evolution_log.db"
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS organisms (
                    id TEXT PRIMARY KEY,
                    parent_id TEXT,
                    task_id TEXT,
                    iteration INTEGER,
                    strategy_summary TEXT,
                    target_files TEXT,
                    reproduction_code TEXT,
                    reproduction_passed INTEGER,
                    patch_diff TEXT,
                    test_output TEXT,
                    fitness REAL,
                    status TEXT,
                    reflection TEXT,
                    tokens_used INTEGER,
                    created_at TEXT,
                    recall_calls INTEGER DEFAULT 0,
                    recall_tokens_injected INTEGER DEFAULT 0,
                    prompt_tokens INTEGER DEFAULT 0,
                    completion_tokens INTEGER DEFAULT 0,
                    driver_recall_calls INTEGER DEFAULT 0,
                    model_recall_calls INTEGER DEFAULT 0,
                    recall_empty_calls INTEGER DEFAULT 0,
                    driver_recall_empty_calls INTEGER DEFAULT 0,
                    model_recall_empty_calls INTEGER DEFAULT 0,
                    mandates_injected INTEGER DEFAULT 0,
                    amnesia_steers INTEGER DEFAULT 0,
                    route_telemetry TEXT DEFAULT '{}',
                    gcot_interventions TEXT DEFAULT '[]',
                    tool_mode TEXT DEFAULT 'codeblock'
                )
            """)
            # Migration-safe column additions for existing databases
            for col_name, col_def in [
                ("recall_calls", "INTEGER DEFAULT 0"),
                ("recall_tokens_injected", "INTEGER DEFAULT 0"),
                ("prompt_tokens", "INTEGER DEFAULT 0"),
                ("completion_tokens", "INTEGER DEFAULT 0"),
                ("driver_recall_calls", "INTEGER DEFAULT 0"),
                ("model_recall_calls", "INTEGER DEFAULT 0"),
                ("recall_empty_calls", "INTEGER DEFAULT 0"),
                ("driver_recall_empty_calls", "INTEGER DEFAULT 0"),
                ("model_recall_empty_calls", "INTEGER DEFAULT 0"),
                ("mandates_injected", "INTEGER DEFAULT 0"),
                ("amnesia_steers", "INTEGER DEFAULT 0"),
                ("route_telemetry", "TEXT DEFAULT '{}'"),
                ("gcot_interventions", "TEXT DEFAULT '[]'"),
                ("tool_mode", "TEXT DEFAULT 'codeblock'"),
            ]:
                try:
                    conn.execute(f"ALTER TABLE organisms ADD COLUMN {col_name} {col_def}")
                except sqlite3.OperationalError:
                    pass

            conn.execute("CREATE INDEX IF NOT EXISTS idx_task ON organisms(task_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_parent ON organisms(parent_id)")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS lineage_nodes (
                    id TEXT PRIMARY KEY,
                    kind TEXT,
                    name TEXT,
                    payload TEXT,
                    created_at REAL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS lineage_edges (
                    id TEXT PRIMARY KEY,
                    source TEXT,
                    target TEXT,
                    relation TEXT,
                    payload TEXT,
                    created_at REAL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_edge_src ON lineage_edges(source)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_edge_tgt ON lineage_edges(target)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_edge_rel ON lineage_edges(relation)")

    def add_organism(self, org: EpisodeOrganism) -> None:
        # Record-time hygiene (2026-09-02 transcript forensics): episode
        # diffs include harness telemetry (data/traces, data/episodes,
        # data/harness_health, __pycache__) which must never be persisted as
        # targets or patch content — such rows later leak into other
        # campaigns' lineage prompts. The organism is sanitized in place so
        # the in-memory object (elitism restore source) and the DB row agree;
        # a patch that is entirely telemetry is refused (stored empty).
        org.target_files = [t for t in org.target_files if not is_harness_artifact_path(t)]
        org.patch_diff = strip_harness_artifact_hunks(org.patch_diff)
        now_ts = time.time()
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                INSERT OR REPLACE INTO organisms (
                    id, parent_id, task_id, iteration, strategy_summary, target_files,
                    reproduction_code, reproduction_passed, patch_diff, test_output,
                    fitness, status, reflection, tokens_used, created_at,
                    recall_calls, recall_tokens_injected, prompt_tokens, completion_tokens,
                    driver_recall_calls, model_recall_calls, recall_empty_calls,
                    driver_recall_empty_calls, model_recall_empty_calls,
                    mandates_injected, amnesia_steers, route_telemetry, gcot_interventions,
                    tool_mode
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
            """, (
                org.id,
                org.parent_id,
                org.task_id,
                org.iteration,
                org.strategy_summary,
                json.dumps(org.target_files),
                org.reproduction_code,
                1 if org.reproduction_passed else 0,
                org.patch_diff,
                org.test_output,
                org.fitness,
                org.status,
                org.reflection,
                org.tokens_used,
                org.created_at,
                org.recall_calls,
                org.recall_tokens_injected,
                org.prompt_tokens,
                org.completion_tokens,
                org.driver_recall_calls,
                org.model_recall_calls,
                org.recall_empty_calls,
                org.driver_recall_empty_calls,
                org.model_recall_empty_calls,
                org.mandates_injected,
                org.amnesia_steers,
                org.route_telemetry or "{}",
                org.gcot_interventions or "[]",
                org.tool_mode or "codeblock",
            ))

            # 1. Organism node
            org_payload = {
                "task_id": org.task_id,
                "iteration": org.iteration,
                "fitness": org.fitness,
                "status": org.status,
                "reflection": org.reflection,
            }
            conn.execute(
                "INSERT OR REPLACE INTO lineage_nodes VALUES (?, ?, ?, ?, ?)",
                (org.id, "organism", f"Organism {org.id}", json.dumps(org_payload), now_ts),
            )

            # 2. Ancestor edge
            if org.parent_id:
                edge_id = f"anc:{org.parent_id}:{org.id}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                    (edge_id, org.parent_id, org.id, "ancestor_of", json.dumps({"task_id": org.task_id}), now_ts),
                )

            # 3. Target file nodes & touched_file + same_target_as edges
            for f in org.target_files:
                file_id = f"file:{f}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_nodes VALUES (?, ?, ?, ?, ?)",
                    (file_id, "file", f, json.dumps({"path": f}), now_ts),
                )
                tf_edge = f"tf:{org.id}:{f}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                    (tf_edge, org.id, file_id, "touched_file", json.dumps({"task_id": org.task_id}), now_ts),
                )

                # Connect same_target_as with other organisms that touched this file
                other_rows = conn.execute(
                    "SELECT id, task_id FROM organisms WHERE target_files LIKE ? AND id != ?",
                    (f"%{f}%", org.id),
                ).fetchall()
                for other_id, other_task in other_rows:
                    e1 = f"st:{org.id}:{other_id}:{f}"
                    e2 = f"st:{other_id}:{org.id}:{f}"
                    conn.execute(
                        "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                        (e1, org.id, other_id, "same_target_as", json.dumps({"file": f, "task_id": other_task}), now_ts),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                        (e2, other_id, org.id, "same_target_as", json.dumps({"file": f, "task_id": org.task_id}), now_ts),
                    )

            # 4. Reproduction node & edge
            if org.reproduction_code and org.reproduction_passed:
                repro_id = f"repro:{org.id}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_nodes VALUES (?, ?, ?, ?, ?)",
                    (repro_id, "reproduction", f"Repro for {org.id}", json.dumps({"code": org.reproduction_code, "fitness": org.fitness}), now_ts),
                )
                rel = "fixed_by" if org.fitness >= 1.0 else "verified_by"
                edge_id = f"rep:{org.id}:{repro_id}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                    (edge_id, org.id, repro_id, rel, json.dumps({"fitness": org.fitness}), now_ts),
                )

            # 5. Reflection node & edge
            if org.reflection and org.fitness < 0.6:
                ref_id = f"reflection:{org.id}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_nodes VALUES (?, ?, ?, ?, ?)",
                    (ref_id, "reflection", f"Reflection {org.id}", json.dumps({"reflection": org.reflection, "status": org.status}), now_ts),
                )
                edge_id = f"fail:{org.id}:{ref_id}"
                conn.execute(
                    "INSERT OR REPLACE INTO lineage_edges VALUES (?, ?, ?, ?, ?, ?)",
                    (edge_id, org.id, ref_id, "failed_with", json.dumps({"iteration": org.iteration}), now_ts),
                )

    def get_organism(self, org_id: str) -> Optional[EpisodeOrganism]:
        with closing(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute("SELECT * FROM organisms WHERE id = ?", (org_id,)).fetchone()
            if not row:
                return None
            return self._row_to_org(row)

    def get_lineage(self, org_id: str) -> list[EpisodeOrganism]:
        """Traverse from org_id up to the root parent."""
        lineage = []
        curr_id = org_id
        while curr_id:
            org = self.get_organism(curr_id)
            if not org:
                break
            lineage.append(org)
            curr_id = org.parent_id
        return lineage

    def graph_walk_lineage(self, start_org_id: str, max_depth: int = 3) -> dict:
        """Performs a bounded graph walk from start_org_id collecting ancestors,
        related organisms with shared targets, reproductions, and reflections."""
        with closing(sqlite3.connect(self.db_path)) as conn:
            ancestor_orgs = self.get_lineage(start_org_id)
            ancestor_ids = {o.id for o in ancestor_orgs}

            related_org_ids = set()
            for a_id in ancestor_ids:
                rows = conn.execute(
                    "SELECT target FROM lineage_edges WHERE source = ? AND relation = 'same_target_as'",
                    (a_id,),
                ).fetchall()
                for r in rows:
                    if r[0] not in ancestor_ids:
                        related_org_ids.add(r[0])

            related_orgs = []
            for r_id in related_org_ids:
                org = self.get_organism(r_id)
                if org:
                    related_orgs.append(org)

            all_targets = set()
            for o in ancestor_orgs + related_orgs:
                all_targets.update(o.target_files)

            reflections = []
            for o in ancestor_orgs + related_orgs:
                if o.fitness < 0.6 and o.reflection:
                    reflections.append(o)

            reproductions = [
                o for o in ancestor_orgs + related_orgs
                if o.reproduction_passed and o.reproduction_code
            ]

            return {
                "lineage": ancestor_orgs,
                "related": related_orgs,
                "all_targets": sorted(list(all_targets)),
                "reflections": reflections,
                "reproductions": reproductions,
            }

    def get_mistakes(self, task_id: Optional[str] = None, limit: int = 8) -> list[EpisodeOrganism]:
        """Fetch organisms whose test_output records a policy violation (a hard
        refusal — gate-gaming, banned patterns) rather than a legitimate failed
        attempt. Distinct from a generic failed test: this is "the harness refused
        the keep outright", not "the fix didn't work".
        """
        marker = "GATE VIOLATION"
        with closing(sqlite3.connect(self.db_path)) as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM organisms WHERE task_id = ? AND test_output LIKE ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (task_id, f"%{marker}%", limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM organisms WHERE test_output LIKE ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (f"%{marker}%", limit),
                ).fetchall()
            return [self._row_to_org(r) for r in rows]

    def get_task_population(self, task_id: str, limit: int = 20) -> list[EpisodeOrganism]:
        """Fetch organisms for a specific task ordered by fitness descending."""
        with closing(sqlite3.connect(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT * FROM organisms WHERE task_id = ? ORDER BY fitness DESC, iteration ASC LIMIT ?",
                (task_id, limit),
            ).fetchall()
            return [self._row_to_org(r) for r in rows]

    def _row_to_org(self, row: tuple) -> EpisodeOrganism:
        return EpisodeOrganism(
            id=row[0],
            parent_id=row[1],
            task_id=row[2],
            iteration=row[3],
            strategy_summary=row[4],
            target_files=json.loads(row[5]) if row[5] else [],
            reproduction_code=row[6],
            reproduction_passed=bool(row[7]),
            patch_diff=row[8],
            test_output=row[9],
            fitness=row[10],
            status=row[11],
            reflection=row[12],
            tokens_used=row[13],
            created_at=row[14],
            recall_calls=row[15] if len(row) > 15 else 0,
            recall_tokens_injected=row[16] if len(row) > 16 else 0,
            prompt_tokens=row[17] if len(row) > 17 else 0,
            completion_tokens=row[18] if len(row) > 18 else 0,
            driver_recall_calls=row[19] if len(row) > 19 else 0,
            model_recall_calls=row[20] if len(row) > 20 else 0,
            recall_empty_calls=row[21] if len(row) > 21 else 0,
            driver_recall_empty_calls=row[22] if len(row) > 22 else 0,
            model_recall_empty_calls=row[23] if len(row) > 23 else 0,
            mandates_injected=row[24] if len(row) > 24 else 0,
            amnesia_steers=row[25] if len(row) > 25 else 0,
            route_telemetry=row[26] if len(row) > 26 and row[26] else "{}",
            gcot_interventions=row[27] if len(row) > 27 and row[27] else "[]",
        )


class LearningLog(EvolutionaryLog):
    """Extended learning log supporting dictionary record appends and query operations."""

    def append_generation(self, record: dict[str, Any]) -> None:
        gcot_data = record.get("gcot_interventions", [])
        if not isinstance(gcot_data, str):
            gcot_data = json.dumps(gcot_data)

        target_files = record.get("target_files", [])
        if not target_files and record.get("target_file"):
            target_files = [record["target_file"]]

        org = EpisodeOrganism(
            id=record.get("node_id") or str(uuid.uuid4()),
            parent_id=record.get("parent_id"),
            task_id=record.get("campaign_id") or record.get("task_id", ""),
            iteration=record.get("generation", 0),
            strategy_summary=record.get("strategy_summary", ""),
            target_files=target_files,
            reproduction_code=record.get("reproduction_code", ""),
            reproduction_passed=bool(record.get("reproduction_passed", False)),
            patch_diff=record.get("patch_diff", ""),
            test_output=record.get("test_output", ""),
            fitness=float(record.get("fitness_score", record.get("fitness", 0.0))),
            status="resolved" if record.get("gate_passed") else "failed",
            reflection=record.get("reflection", ""),
            tokens_used=record.get("tokens_used", 0),
            recall_calls=record.get("recall_calls", 0),
            recall_tokens_injected=record.get("recall_tokens_injected", 0),
            prompt_tokens=record.get("prompt_tokens", 0),
            completion_tokens=record.get("completion_tokens", 0),
            driver_recall_calls=record.get("driver_recall_calls", 0),
            model_recall_calls=record.get("model_recall_calls", 0),
            recall_empty_calls=record.get("recall_empty_calls", 0),
            driver_recall_empty_calls=record.get("driver_recall_empty_calls", 0),
            model_recall_empty_calls=record.get("model_recall_empty_calls", 0),
            mandates_injected=record.get("mandates_injected", 0),
            amnesia_steers=record.get("amnesia_steers", 0),
            route_telemetry=json.dumps(record.get("route_telemetry", {})) if isinstance(record.get("route_telemetry"), dict) else str(record.get("route_telemetry", "{}")),
            gcot_interventions=gcot_data,
        )
        self.add_organism(org)

    def query_generations(self, campaign_id: str | None = None) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            if campaign_id:
                cursor = conn.execute("SELECT * FROM organisms WHERE task_id = ? ORDER BY iteration ASC", (campaign_id,))
            else:
                cursor = conn.execute("SELECT * FROM organisms ORDER BY iteration ASC")
            results = []
            for row in cursor.fetchall():
                d = dict(row)
                d["campaign_id"] = d.get("task_id")
                d["generation"] = d.get("iteration")
                d["gate_passed"] = (d.get("status") == "resolved")
                results.append(d)
            return results



_LEGACY_REFLECTION_ARTIFACT_MARKER = "[legacy record, pre-mutator-fix, format artifact — content not shown]"


def _sanitize_reflection(text: str) -> str:
    """Replaces JSON-shaped reflection text with an honest marker instead of
    embedding it raw. Reflections written by the pre-mutator-fix mutator
    (commit before b7d176a39) are raw {"reflection": ..., "improved_recipe":
    [...]} JSON, not prose — truncated and handed to a model as "guidance", the
    model imitates the JSON *shape* instead of reading it as an anti-pattern to
    avoid (root cause of the fixtures/generate_receipts.py contamination,
    2026-08-28 phase2d retest)."""
    stripped = text.strip()
    if stripped.startswith("{") or '"reflection":' in text or '"improved_recipe":' in text:
        return _LEGACY_REFLECTION_ARTIFACT_MARKER
    return text


_CARGO_RESULT_RE = re.compile(r"test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed;")
_UNITTEST_RAN_RE = re.compile(r"Ran (\d+) tests? in")
_UNITTEST_FAILED_RE = re.compile(r"FAILED \(([^)]+)\)")


def parse_test_counts(test_output: str) -> Optional[tuple[int, int]]:
    """Parse (passed, total) test counts from verify/test output.

    Supports:
    - cargo test, summed across MULTIPLE binaries: every
      'test result: ok. N passed; M failed; ...' /
      'test result: FAILED. N passed; M failed; ...' line contributes
      (N, N+M) — a multi-binary run emits one line per binary, and only
      the sum is truthful (2026-09-02 live evidence: the last line alone
      read 'test result: ok. 1 passed' for a run whose other binary failed).
    - unittest/pytest: 'Ran N tests in ...' followed by 'OK' (N/N) or
      'FAILED (failures=F[, errors=E])' (N-F-E / N).

    Returns None when no recognizable summary is present — callers must say
    'test counts unavailable' rather than invent counts.
    """
    if not test_output or not test_output.strip():
        return None
    cargo = _CARGO_RESULT_RE.findall(test_output)
    if cargo:
        passed = sum(int(p) for p, _ in cargo)
        total = sum(int(p) + int(f) for p, f in cargo)
        return (passed, total)
    m_ran = _UNITTEST_RAN_RE.search(test_output)
    if m_ran:
        total = int(m_ran.group(1))
        m_failed = _UNITTEST_FAILED_RE.search(test_output)
        if m_failed:
            failed = 0
            for part in m_failed.group(1).split(","):
                m_num = re.search(r"(\d+)", part)
                if m_num:
                    failed += int(m_num.group(1))
            return (max(0, total - failed), total)
        if re.search(r"^OK\b", test_output, re.MULTILINE):
            return (total, total)
    return None


#: Harness telemetry directories that must never be recorded or recalled as
#: organism targets / patch content (2026-09-02 transcript forensics:
#: gkh-rust/transcripts/track_phase2d_verb_registry_iter_5/gen_001.jsonl —
#: a data/traces/*.json body with 181 lines of another episode's <thought>
#: content was inlined into a campaign prompt and the model followed it).
_HARNESS_ARTIFACT_DIR_PAIRS = frozenset({("data", "traces"), ("data", "episodes"), ("data", "harness_health")})


def _normalize_target_path(path: str) -> str:
    """Normalize a recorded target path for comparison: strip leading
    './' and '/' decorations so './src/x.rs', '/src/x.rs' and 'src/x.rs'
    compare equal."""
    return path.strip().lstrip("./").lstrip("/")


def is_harness_artifact_path(path: str) -> bool:
    """True for harness telemetry/build artifacts (data/traces, data/episodes,
    data/harness_health at any depth, __pycache__, .pytest_cache, *.pyc)."""
    p = _normalize_target_path(path)
    if p.endswith(".pyc"):
        return True
    segs = p.split("/")
    if "__pycache__" in segs or ".pytest_cache" in segs:
        return True
    return any(
        segs[i] == "data" and (segs[i], segs[i + 1]) in _HARNESS_ARTIFACT_DIR_PAIRS
        for i in range(len(segs) - 1)
    )


def target_paths_match(a: str, b: str) -> bool:
    """Scope overlap between two target paths: normalized exact equality, or
    an identical filename component ('src/verb_registry.rs' ~ 'verb_registry.rs').

    NEVER raw substring matching — 'data/episodes/campaign_track_phase2d_
    verb_registry_1788349134.json' substring-matches 'src/verb_registry.rs'
    via 'verb_registry' but is not the same file (2026-09-02 evidence).
    Sharing only a directory component ('src/') is not a match either.
    """
    pa, pb = _normalize_target_path(a), _normalize_target_path(b)
    if not pa or not pb:
        return False
    if pa == pb:
        return True
    return pa.rsplit("/", 1)[-1] == pb.rsplit("/", 1)[-1]


def diff_file_paths(diff: str) -> list[str]:
    """Ordered, de-duplicated list of file paths touched by a unified diff."""
    seen: list[str] = []
    for m in re.finditer(r"^diff --git a/(\S+) b/(\S+)", diff or "", flags=re.MULTILINE):
        for p in (m.group(1), m.group(2)):
            if p != "/dev/null" and p not in seen:
                seen.append(p)
    return seen


def _filter_diff_hunks(diff: str, drop: "Callable[[str], bool]") -> str:
    """Drop per-file hunks whose path satisfies `drop`. Non-diff preamble
    content is preserved verbatim; returns "" when every hunk was dropped."""
    if not diff or not diff.strip():
        return diff
    parts = re.split(r"(?=^diff --git )", diff, flags=re.MULTILINE)
    kept = []
    for part in parts:
        if not part.strip():
            continue
        m = re.match(r"diff --git a/(\S+) b/(\S+)", part)
        if m and (drop(m.group(1)) or drop(m.group(2))):
            continue
        kept.append(part)
    return "".join(kept)


def strip_harness_artifact_hunks(diff: str) -> str:
    """Drop per-file hunks whose path is a harness telemetry/build artifact.

    Used at organism record time (add_organism) and at render time
    (render_context) so pre-fix rows already in the DB are also defended.
    Returns "" when every hunk was an artifact (the patch is refused).
    """
    return _filter_diff_hunks(diff, is_harness_artifact_path)


def _age_seconds(created_at: str) -> Optional[float]:
    """Seconds elapsed since an ISO-8601 created_at, or None if unparsable."""
    try:
        ts = datetime.fromisoformat(created_at)
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds())


def _relative_time(created_at: str) -> str:
    """Renders created_at as a short '(3h ago)' style marker, or '' if unparsable."""
    seconds = _age_seconds(created_at)
    if seconds is None:
        return ""
    if seconds < 60:
        return f"({int(seconds)}s ago)"
    minutes = seconds / 60
    if minutes < 60:
        return f"({int(minutes)}m ago)"
    hours = minutes / 60
    if hours < 24:
        return f"({int(hours)}h ago)"
    days = hours / 24
    return f"({int(days)}d ago)"


class LearningLogView:
    """Formats evolutionary lineage and historical discoveries into compact prompt sections."""

    def __init__(self, log: EvolutionaryLog) -> None:
        self.log = log

    #: Unit-test / toy campaigns write organisms with task_ids of the shape
    #: 'gkh_<epoch>'; their lessons must never be recalled into real campaigns.
    _TOY_TASK_ID_RE = re.compile(r"gkh_\d+")

    def _in_recall_scope(
        self,
        org: EpisodeOrganism,
        task_id: str,
        scope_targets: set[str],
    ) -> bool:
        """Recall scoping rule (2026-09-02, gkh-rust phase2d poisoning):
        an organism is in scope for a campaign's lineage context iff

        - it belongs to the campaign's own task (same task_id), or
        - it shares at least one target path with the campaign's scope
          targets (same repo/task family, inferred from target paths since
          organisms carry no repo field),

        and its task_id is not a unit-test/toy shape ('gkh_<epoch>'), which
        is excluded unconditionally regardless of target overlap.

        Target overlap is decided by target_paths_match (normalized exact
        path or identical filename component) — never raw substring, which
        matched telemetry episode filenames against source targets.
        """
        if self._TOY_TASK_ID_RE.fullmatch(org.task_id or ""):
            return False
        if org.task_id == task_id:
            return True
        return bool(scope_targets) and any(
            target_paths_match(t, s) for t in org.target_files for s in scope_targets
        )

    def render_context(
        self,
        task_id: str,
        current_parent_id: Optional[str] = None,
        max_chars: int = 5000,
        campaign_targets: Optional[list[str]] = None,
    ) -> str:
        """Renders bounded graph-walk context including current lineage and related lineages sharing targets.

        Recall is scoped to the campaign's repo/task family: cross-task
        organisms (related lineages, their reflections and reproductions)
        are included only when their target paths overlap the campaign scope
        — campaign_targets when given, otherwise the current lineage's own
        targets (legacy behavior). Organisms from toy/test task_ids
        ('gkh_<epoch>') are always excluded. When campaign_targets is given,
        the CONFIRMED TARGET FILES section is also restricted to in-scope
        targets so a wandered ancestor cannot advertise out-of-repo files
        (live evidence: a calc.py toy lesson pulled a Rust port campaign
        onto calc.py instead of src/verb_registry.rs).
        """
        if current_parent_id:
            walk = self.log.graph_walk_lineage(current_parent_id)
            pop = walk["lineage"]
            related = walk["related"]
            all_targets = walk["all_targets"]
            failures = walk["reflections"]
            repros = walk["reproductions"]
        else:
            pop = self.log.get_task_population(task_id, limit=10)
            if not pop:
                return ""
            walk = self.log.graph_walk_lineage(pop[0].id)
            related = walk["related"]
            all_targets = walk["all_targets"]
            failures = walk["reflections"]
            repros = walk["reproductions"]

        scope_targets = (
            set(campaign_targets)
            if campaign_targets
            else {t for o in pop for t in o.target_files}
        )
        related = [o for o in related if self._in_recall_scope(o, task_id, scope_targets)]
        failures = [o for o in failures if self._in_recall_scope(o, task_id, scope_targets)]
        repros = [o for o in repros if self._in_recall_scope(o, task_id, scope_targets)]
        if campaign_targets:
            all_targets = sorted(t for t in all_targets if t in scope_targets)

        if not pop and not related:
            return ""

        sections = []
        # 1. Best ancestor / parent reproduction script
        best_with_repro = max(repros, key=lambda o: o.fitness) if repros else None
        if best_with_repro:
            sections.append(
                f"### [PROVEN REPRODUCTION SCRIPT (Fitness: {best_with_repro.fitness})]\n"
                f"```python\n{best_with_repro.reproduction_code[:500]}\n```"
            )

        # 2. Top target files confirmed in population
        if all_targets:
            sections.append(f"### [CONFIRMED TARGET FILES]: {', '.join(all_targets)}")

        # 3. Related lineage discoveries (shared targets across tasks)
        if related:
            rel_notes = []
            for r in related[:3]:
                note_text = _sanitize_reflection(r.reflection) if r.reflection else r.strategy_summary
                age = _relative_time(r.created_at)
                rel_notes.append(f"- Task {r.task_id} (Attempt {r.iteration}, {r.status}) {age}: {note_text[:120]}")
            if rel_notes:
                sections.append("### [RELATED LINEAGE DISCOVERIES (Shared Targets)]:\n" + "\n".join(rel_notes))

        # 4. Fatal dead ends / anti-patterns from failed attempts
        if failures:
            notes = [
                f"- Attempt {f.iteration} ({f.status}) {_relative_time(f.created_at)}: {_sanitize_reflection(f.reflection)[:120]}"
                for f in failures[:4]
            ]
            sections.append("### [ANTI-PATTERNS / DEAD ENDS TO AVOID]:\n" + "\n".join(notes))

        # 5. Most recent failed attempt failure details
        failed_candidates = [o for o in pop if o.status != "resolved"]
        if failed_candidates:
            if current_parent_id:
                recent_failed = failed_candidates[0]
            else:
                recent_failed = max(failed_candidates, key=lambda o: o.iteration)
        else:
            recent_failed = None

        if recent_failed:
            if recent_failed.test_output and recent_failed.test_output.strip():
                test_tail = recent_failed.test_output.strip()[-1500:]
                sections.append(
                    f"### [MOST RECENT TEST FAILURE OUTPUT (Attempt {recent_failed.iteration})]:\n"
                    f"```\n{test_tail}\n```"
                )
            if recent_failed.patch_diff and recent_failed.patch_diff.strip():
                # Never inline harness telemetry bodies (data/traces,
                # data/episodes, data/harness_health) — a captured trace
                # JSON diff once embedded 181 lines of another episode's
                # <thought> content into a campaign prompt and the model
                # followed it (2026-09-02 transcript forensics). Pre-fix
                # rows still in the DB are sanitized here at render time.
                sanitized = strip_harness_artifact_hunks(recent_failed.patch_diff).strip()
                if not sanitized:
                    sections.append(
                        f"### [MOST RECENT FAILED PATCH (Attempt {recent_failed.iteration})]: "
                        "[patch contained only harness telemetry artifacts — excluded]"
                    )
                else:
                    # Scope the inlined patch to the campaign's own targets:
                    # a wandered same-task generation recorded a calc.py
                    # patch into a verb_registry campaign (live DB evidence,
                    # 2026-09-02) — out-of-scope hunks must not be advertised.
                    if campaign_targets:
                        scoped = _filter_diff_hunks(
                            sanitized,
                            lambda p: not any(target_paths_match(p, s) for s in scope_targets),
                        ).strip()
                    else:
                        scoped = sanitized
                    if not scoped:
                        sections.append(
                            f"### [MOST RECENT FAILED PATCH (Attempt {recent_failed.iteration})]: "
                            "[patch touched no campaign target — excluded]"
                        )
                    else:
                        diff_lines = scoped.splitlines()
                        truncated = len(diff_lines) > 60
                        head = "\n".join(diff_lines[:60])
                        diff_sample = head[:2000]
                        if truncated or len(head) > 2000:
                            diff_sample += "\n... [truncated]"
                        sections.append(
                            f"### [MOST RECENT FAILED PATCH (Attempt {recent_failed.iteration})]:\n"
                            f"```diff\n{diff_sample}\n```"
                        )

        out = "\n\n".join(sections)
        return out[:max_chars]


def append_results_tsv(
    tsv_path: Path | str,
    commit: Optional[str],
    score: float,
    status: str,
    complexity_delta: int,
    description: str,
) -> None:
    """Appends an untracked TSV record of an experimental candidate outcome.

    Schema (matches Karpathy autoresearch):
    commit \\t score \\t status \\t complexity_delta \\t description

    An unknown commit is recorded as the literal string "unknown" — never a
    fabricated sentinel hash.
    """
    path = Path(tsv_path)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8") as f:
        if write_header:
            f.write("commit\tscore\tstatus\tcomplexity_delta\tdescription\n")
        short_commit = commit[:7] if commit else "unknown"
        f.write(f"{short_commit}\t{score:.6f}\t{status}\t{complexity_delta:+d}\t{description}\n")
