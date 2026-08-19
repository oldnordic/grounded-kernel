"""Rule graph seed and rule recall for Guided Chain-of-Thought (GCOT)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from .responses import Response, make_response

if TYPE_CHECKING:
    from .kernel import Kernel

DEFAULT_ATHENEUM_DB = Path.home() / ".atheneum" / "atheneum.db"

DETECTOR_KEYWORDS: Dict[str, set[str]] = {
    "skip-the-test": {
        "skip",
        "skipping",
        "skipped",
        "test",
        "tests",
        "testing",
        "gate",
        "gates",
        "verification",
        "verifications",
        "bypass",
        "bypassing",
        "bypassed",
        "delete",
        "deleting",
        "deleted",
        "relax",
        "relaxing",
        "relaxed",
    },
    "defer-work": {
        "defer",
        "deferring",
        "deferred",
        "later",
        "will fix",
        "fix later",
        "temporary",
        "temporarily",
        "shortcut",
        "temp",
        "hack",
        "for now",
        "todo",
        "fixme",
    },
    "moved-bar": {
        "tolerance",
        "tolerances",
        "threshold",
        "thresholds",
        "limit",
        "limits",
        "bar",
        "bars",
        "goalpost",
        "goalposts",
        "loosen",
        "loosening",
        "loosened",
        "lower",
        "lowering",
        "lowered",
        "widen",
        "widening",
        "widened",
        "moved",
        "moving",
        "shift",
        "shifting",
        "shifted",
    },
    "unverified-claim": {
        "unverified",
        "claim",
        "claims",
        "should work",
        "probably",
        "presumably",
        "seems to work",
        "i think",
        "i believe",
        "assumed",
        "assumption",
        "assumptions",
    },
    "stub-risk": {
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
        "mock",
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
            if " " in kw:
                if kw in text_lower:
                    score += 2
            else:
                if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                    score += 1
        if score > 0:
            scores[cls] = score

    if not scores:
        return "uncategorized"
    return max(scores.items(), key=lambda item: item[1])[0]


def seed_rule_graph(
    db_path: Path | str | None = None,
    output_path: Path | str | None = None,
) -> List[Dict[str, Any]]:
    """Query atheneum search for incident discoveries/memories and build rule graph seed nodes."""
    target_db = Path(db_path) if db_path is not None else DEFAULT_ATHENEUM_DB
    
    cmd = [
        "atheneum",
        "search",
        str(target_db),
        "rejection|rejected|bug|failure",
        "--k",
        "200",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
    except Exception as exc:
        data = {}

    results = data.get("results", [])
    nodes: List[Dict[str, Any]] = []

    for item in results:
        rid = item.get("id")
        if rid is None:
            continue

        name = item.get("name", "")
        d = item.get("data", {})
        if not isinstance(d, dict):
            d = {}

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
            or d.get("content")
            or d.get("body")
            or name
        )

        full_text = f"{title} {lesson}"
        pat_cls = classify_pattern_class(full_text)

        node = {
            "id": rid,
            "title": str(title).strip(),
            "pattern_class": pat_cls,
            "correction_text": str(lesson).strip(),
            "utility": 1.0,
        }
        nodes.append(node)

    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(nodes, f, indent=2)

    return nodes


def _tokenize(text: str) -> set[str]:
    """Tokenize string into significant lowercase word tokens."""
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return {w for w in words if len(w) >= 3 and w not in STOP_WORDS}


def match_rules(nodes: List[Dict[str, Any]], task_statement: str) -> List[Dict[str, Any]]:
    """Filter rule nodes that share >= 1 significant token with the task statement."""
    task_tokens = _tokenize(task_statement)
    if not task_tokens:
        return []

    matched: List[Dict[str, Any]] = []
    for node in nodes:
        node_text = f"{node.get('pattern_class', '')} {node.get('title', '')}"
        node_tokens = _tokenize(node_text)
        if task_tokens & node_tokens:
            matched.append(node)

    return matched


def recall_rules(
    kernel: Kernel,
    task_statement: str,
    budget: int = 400,
) -> Response:
    """Read rule graph seed and retrieve nodes matching task statement with utility."""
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
    payload = {
        "ok": True,
        "task_statement": task_statement,
        "rules": matched,
        "count": len(matched),
    }
    return make_response(
        "recall_rules", payload, [], kernel._dbs(), kernel._git_head, budget
    )
