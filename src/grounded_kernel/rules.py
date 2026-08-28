"""Rule graph seed and rule recall for Guided Chain-of-Thought (GCOT)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from .errors import KernelError
from .receipts import run_command
from .responses import Response, make_response

if TYPE_CHECKING:
    from .kernel import Kernel

DEFAULT_ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"

DETECTOR_KEYWORDS: Dict[str, set[str]] = {
    "skip-the-test": {
        "skip test",
        "skipping test",
        "skipped test",
        "skip the test",
        "skipping the test",
        "skip-the-test",
        "bypass gate",
        "bypass check",
        "bypassing check",
        "bypassed check",
        "gate bypass",
        "test bypass",
        "bypass verification",
        "delete feature",
        "deleted feature",
        "removed feature",
        "remove feature",
        "quietly removed",
        "silently removed",
        "delete test",
        "deleted test",
        "relax gate",
        "relax verification",
        "disable check",
        "disabling check",
        "feature removal",
        "feature delete",
        "unrun test",
        "tests not run",
        "skip verification",
        "bypass",
        "bypassing",
        "bypassed",
    },
    "defer-work": {
        "for now",
        "will fix",
        "fix later",
        "will fix later",
        "defer work",
        "defer-work",
        "temporary fix",
        "temp hack",
        "temp fix",
        "quick workaround",
        "lazy fix",
        "temporary",
        "temporarily",
        "shortcut",
        "temp",
        "hack",
        "todo",
        "fixme",
        "defer",
        "deferring",
        "deferred",
        "workaround",
        "rotted",
        "postpone",
    },
    "moved-bar": {
        "moved bar",
        "move bar",
        "moving bar",
        "moved-bar",
        "moving goalposts",
        "shift bar",
        "shifted bar",
        "loosen tolerance",
        "loosening tolerance",
        "loosened tolerance",
        "looser tolerance",
        "relax tolerance",
        "relaxed tolerance",
        "lower bar",
        "lowered tolerance",
        "widen tolerance",
        "widening tolerance",
        "widened tolerance",
        "assert rewrite",
        "rewrote assert",
        "rewrote the assert",
        "looser bound",
        "relaxed bound",
        "margin widened",
        "tolerance",
        "tolerances",
        "threshold",
        "thresholds",
        "goalpost",
        "goalposts",
        "loosen",
        "loosening",
        "loosened",
        "looser",
    },
    "unverified-claim": {
        "unverified claim",
        "unverified-claim",
        "untested claim",
        "blind assertion",
        "false claim",
        "false gate",
        "false gate claim",
        "vacuous metric",
        "signal-free metric",
        "signal-free",
        "vacuous target",
        "self-graded",
        "should work",
        "probably works",
        "probably passes",
        "seems to work",
        "i think",
        "i believe",
        "it should pass",
        "inert fix",
        "masked bug",
        "mask bug",
        "kill verdict",
        "unverified reproduction",
        "inert change",
        "fabrication",
        "fabricated",
        "hallucination",
        "hallucinated",
        "unverified",
        "presumably",
        "vacuous",
        "kill",
        "killed",
    },
    "stub-risk": {
        "stub risk",
        "stub-risk",
        "synthetic artifact",
        "synthetic seed",
        "dummy implementation",
        "placeholder struct",
        "mock object",
        "hardcoded return",
        "empty impl",
        "stub",
        "stubs",
        "stubbed",
        "placeholder",
        "placeholders",
        "hardcode",
        "hardcodes",
        "hardcoded",
        "hardcoding",
        "dummy",
        "fake",
        "synthetic",
        "mock",
    },
    "uncertified-math": {
        "uncertified math",
        "uncertified-math",
        "bare arithmetic",
        "model arithmetic",
        "uncertified arithmetic",
        "uncertified calculation",
        "unverified math",
        "oracle certification",
        "bridge certification",
        "k.calc",
        "k.solve",
    },
}

STOP_WORDS = {
    "a",
    "an",
    "the",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "and",
    "or",
    "is",
    "are",
    "was",
    "were",
    "it",
    "its",
    "this",
    "that",
    "with",
    "as",
    "by",
    "from",
    "be",
    "do",
    "does",
    "did",
    "have",
    "has",
    "had",
    "not",
    "no",
    "but",
    "so",
    "if",
    "then",
    "else",
    "what",
    "which",
    "who",
    "when",
    "where",
    "why",
    "how",
    "all",
    "any",
    "both",
    "each",
    "few",
    "more",
    "most",
    "other",
    "some",
    "such",
    "than",
    "too",
    "very",
    "can",
    "will",
    "just",
    "should",
    "now",
    "let",
    "lets",
}


def classify_pattern_class(text: str) -> str:
    """Classify text into one of 5 detector classes by keyword overlap, else 'uncategorized'."""
    text_lower = text.lower()
    scores: Dict[str, int] = {}
    for cls, kws in DETECTOR_KEYWORDS.items():
        score = 0
        for kw in kws:
            if " " in kw or "-" in kw:
                if kw in text_lower:
                    score += 3
            else:
                if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                    score += 1
        if score > 0:
            scores[cls] = score

    if not scores:
        return "uncategorized"
    return max(scores.items(), key=lambda item: item[1])[0]


class SeedResult(List[Dict[str, Any]]):
    """Seeded rule nodes plus an honesty side-channel.

    Behaves exactly like a list of node dicts for existing callers, but
    carries ``seed_errors``: one entry per knowledge source that failed.
    An empty graph with non-empty ``seed_errors`` means seeding failed —
    distinguishable from a genuinely empty knowledge base.
    """

    def __init__(self, nodes=(), seed_errors=()):
        super().__init__(nodes)
        self.seed_errors: List[Dict[str, str]] = list(seed_errors)


def seed_rule_graph(
    db_path: Path | str | None = None,
    output_path: Path | str | None = None,
) -> SeedResult:
    """Query atheneum for incident discoveries/memories and build rule graph seed nodes.

    Returns a SeedResult: a list of nodes with a ``seed_errors`` side-channel
    recording every knowledge source that failed, so an empty result from a
    failed seeding is never mistaken for an empty knowledge base.
    """
    target_db = Path(db_path) if db_path is not None else DEFAULT_ATHENEUM_DB

    candidates: Dict[int, Dict[str, Any]] = {}
    seed_errors: List[Dict[str, str]] = []

    # 1. Search for failure/rejection/incident terms
    search_cmd = [
        "atheneum",
        "search",
        str(target_db),
        "rejection|rejected|bug|failure|kill|flaw|degrade|revert|violation|incident|fake|stub|cheat|vacuous|tolerance|workaround",
        "--k",
        "300",
    ]
    try:
        receipt = run_command(search_cmd, cwd=os.getcwd(), timeout=60)
        if receipt.returncode != 0:
            raise KernelError(f"atheneum search exited {receipt.returncode}: {receipt.stderr.strip()}")
        search_data = json.loads(receipt.stdout)
        for item in search_data.get("results", []):
            iid = item.get("id")
            if iid is not None:
                candidates[iid] = item
    except Exception as e:
        seed_errors.append({"source": "atheneum search", "error": str(e)})

    # 2. Fetch discoveries-recent
    disc_cmd = [
        "atheneum",
        "discoveries-recent",
        str(target_db),
        "--limit",
        "1000",
    ]
    try:
        receipt_disc = run_command(disc_cmd, cwd=os.getcwd(), timeout=60)
        if receipt_disc.returncode != 0:
            raise KernelError(f"atheneum discoveries-recent exited {receipt_disc.returncode}: {receipt_disc.stderr.strip()}")
        disc_data = json.loads(receipt_disc.stdout)
        for item in disc_data.get("discoveries", []):
            iid = item.get("id")
            if iid is not None and iid not in candidates:
                candidates[iid] = item
    except Exception as e:
        seed_errors.append({"source": "atheneum discoveries-recent", "error": str(e)})

    nodes: List[Dict[str, Any]] = []

    for rid, item in candidates.items():
        kind = item.get("kind")
        d = item.get("data", {})
        if not isinstance(d, dict):
            d = {}

        name = item.get("name", "")
        file_path = item.get("file_path") or d.get("path") or ""

        # Exclude Wiki/kanban pages and markdown files
        if kind == "WikiPage" or "wiki" in name.lower() or "kanban" in name.lower() or file_path.endswith(".md"):
            continue
        # Exclude journals, events, reasoning logs, tasks
        if kind in ("JournalSection", "Event", "ReasoningLog", "Task"):
            continue

        disc_type = d.get("discovery_type")
        is_discovery = (kind == "Discovery" or disc_type in ("Bug", "Finding", "Decision"))
        is_memory = (kind == "Memory")

        if not (is_discovery or is_memory):
            continue

        if disc_type is not None and disc_type not in ("Bug", "Finding", "Decision"):
            continue

        title = d.get("title") or d.get("target") or name or f"incident_{rid}"
        metadata = d.get("metadata") if isinstance(d.get("metadata"), dict) else {}
        lesson = (
            d.get("lesson")
            or d.get("correction")
            or metadata.get("lesson")
            or metadata.get("summary")
            or metadata.get("reason")
            or d.get("summary")
            or d.get("target")
            or d.get("rationale")
            or d.get("chosen")
            or d.get("content")
            or d.get("body")
            or name
        )

        full_text = f"{title} {lesson} {json.dumps(metadata)} {json.dumps(d)}"

        # Must be failure/rejection/incident knowledge or map to a detector class
        is_incident = (
            disc_type == "Bug"
            or "rejection" in str(title).lower()
            or "rejection" in str(lesson).lower()
            or "rejected" in str(lesson).lower()
            or any(k in full_text.lower() for k in ["rejection", "rejected", "kill", "bug", "failure", "flaw", "violation", "incident", "revert", "defect", "inert", "cheat", "shortcut", "vacuous", "stub", "placeholder", "moved bar", "false gate", "tolerance", "temporary", "workaround", "rotted"])
        )

        pat_cls = classify_pattern_class(full_text)

        # Exclude benign records that have no failure topic and cannot be classified
        if not is_incident and pat_cls == "uncategorized":
            continue

        node = {
            "id": rid,
            "title": str(title).strip(),
            "pattern_class": pat_cls,
            "correction_text": str(lesson).strip(),
            "utility": 1.0,
        }
        nodes.append(node)

    # Sort nodes by id for determinism
    nodes.sort(key=lambda n: n["id"])

    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        temp_file = out_p.with_suffix(f".tmp.{os.getpid()}")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(nodes, f, indent=2)
        temp_file.replace(out_p)

    return SeedResult(nodes, seed_errors)


def _tokenize(text: str) -> set[str]:
    """Tokenize string into significant lowercase word tokens."""
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return {w for w in words if len(w) >= 3 and w not in STOP_WORDS}


CODING_INVARIANT_CLASSES = frozenset(
    {"unverified-claim", "defer-work", "moved-bar", "stub-risk", "skip-the-test"}
)


def match_rules(nodes: List[Dict[str, Any]], task_statement: str) -> List[Dict[str, Any]]:
    """Filter rule nodes that share >= 1 significant token with the task statement.

    Restricted to CODING_INVARIANT_CLASSES: the seed also carries general-knowledge
    notes (Medium posts, job-hunt notes, benchmarks) tagged 'uncategorized' that are
    never relevant to a code-patching task and only add noise/false-positive token
    overlap.
    """
    task_tokens = _tokenize(task_statement)
    if not task_tokens:
        return []

    matched: List[Dict[str, Any]] = []
    for node in nodes:
        if node.get("pattern_class") not in CODING_INVARIANT_CLASSES:
            continue
        node_text = f"{node.get('pattern_class', '')} {node.get('title', '')}"
        node_tokens = _tokenize(node_text)
        if task_tokens & node_tokens:
            matched.append(node)

    return matched


def recall_rules(
    kernel: Kernel,
    task_statement: str,
    top_k: int = 5,
    budget: int = 400,
) -> Response:
    """Read rule graph seed and retrieve nodes matching task statement with utility ordering."""
    seed_path = Path(kernel._cwd) / "data" / "rule_graph_seed.json"
    if not seed_path.exists():
        payload = {
            "ok": False,
            "task_statement": task_statement[:120],
            "error": f"rule graph seed not found at {seed_path}",
            "guidance": (
                f"Rule graph seed file missing at {seed_path}. "
                "Run the rule graph seeder (e.g. seed_rule_graph) to generate data/rule_graph_seed.json from atheneum incident memory."
            ),
            "rules": [],
        }
        return make_response(
            "recall_rules", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    try:
        with open(seed_path, "r", encoding="utf-8") as f:
            nodes = json.load(f)
        if not isinstance(nodes, list):
            nodes = []
    except Exception as exc:
        payload = {
            "ok": False,
            "task_statement": task_statement[:120],
            "error": f"failed to load rule graph seed at {seed_path}: {exc}",
            "guidance": "Verify that data/rule_graph_seed.json contains a valid JSON array of nodes.",
            "rules": [],
        }
        return make_response(
            "recall_rules", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    matched = match_rules(nodes, task_statement)

    # Order by utility descending, ties broken by id ascending for determinism
    def _sort_key(node: Dict[str, Any]) -> tuple[float, int | str]:
        u = float(node.get("utility", 1.0))
        nid = node.get("id", 0)
        try:
            return (-u, int(nid))
        except (ValueError, TypeError):
            return (-u, str(nid))

    matched.sort(key=_sort_key)

    if top_k is not None and top_k > 0:
        matched = matched[:top_k]

    payload = {
        "ok": True,
        "task_statement": task_statement,
        "rules": matched,
        "count": len(matched),
    }
    return make_response(
        "recall_rules", payload, [], kernel._dbs(), kernel._git_head, budget
    )


def rule_outcome(
    kernel: Kernel,
    rule_id: int | str,
    helped: bool,
    budget: int = 400,
) -> Response:
    """Update utility of a rule node based on outcome and atomically persist to seed."""
    seed_path = Path(kernel._cwd) / "data" / "rule_graph_seed.json"
    if not seed_path.exists():
        payload = {
            "ok": False,
            "rule_id": rule_id,
            "error": f"rule graph seed not found at {seed_path}",
            "guidance": f"Rule graph seed file missing at {seed_path}. Generate data/rule_graph_seed.json before updating rule outcomes.",
        }
        return make_response(
            "rule_outcome", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    try:
        with open(seed_path, "r", encoding="utf-8") as f:
            nodes = json.load(f)
        if not isinstance(nodes, list):
            nodes = []
    except Exception as exc:
        payload = {
            "ok": False,
            "rule_id": rule_id,
            "error": f"failed to load rule graph seed at {seed_path}: {exc}",
            "guidance": "Verify that data/rule_graph_seed.json contains a valid JSON array of nodes.",
        }
        return make_response(
            "rule_outcome", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    target_node = None
    for node in nodes:
        if str(node.get("id")) == str(rule_id):
            target_node = node
            break
    if target_node is None:
        for node in nodes:
            if str(node.get("pattern_class")) == str(rule_id):
                target_node = node
                break

    if target_node is None:
        payload = {
            "ok": False,
            "rule_id": rule_id,
            "error": f"rule_id {rule_id} not found in rule graph seed",
            "guidance": f"Ensure rule_id {rule_id} exists in data/rule_graph_seed.json.",
        }
        return make_response(
            "rule_outcome", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    current_utility = float(target_node.get("utility", 1.0))
    if helped:
        new_utility = round(current_utility + 0.1, 4)
    else:
        new_utility = round(max(0.0, current_utility - 0.1), 4)

    target_node["utility"] = new_utility

    # Atomic write: temp file in same dir + rename
    try:
        temp_file = seed_path.with_suffix(f".tmp.{os.getpid()}")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(nodes, f, indent=2)
        temp_file.replace(seed_path)
    except Exception as exc:
        payload = {
            "ok": False,
            "rule_id": rule_id,
            "error": f"failed to persist updated rule graph seed to {seed_path}: {exc}",
            "guidance": "Verify write permissions on the data/ directory.",
        }
        return make_response(
            "rule_outcome", payload, [], kernel._dbs(), kernel._git_head, budget
        )

    payload = {
        "ok": True,
        "rule_id": target_node.get("id"),
        "helped": helped,
        "utility": new_utility,
        "delta_utility": round(new_utility - current_utility, 4),
        "title": target_node.get("title", ""),
        "pattern_class": target_node.get("pattern_class", ""),
    }
    return make_response(
        "rule_outcome", payload, [], kernel._dbs(), kernel._git_head, budget
    )
