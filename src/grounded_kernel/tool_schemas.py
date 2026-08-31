# Scoped per-phase tool schemas for native function calling (FR2).
#
# Derived from the canonical Kernel verb registry with <=12 verbs per phase,
# <=120 char descriptions (leanness rule), and <=3KB total serialized schema
# to ensure prefix-caching friendliness.

import inspect
import json
from typing import Any, Dict, List, Optional, Union

from .kernel import VERBS, Kernel

PHASE_VERBS: Dict[str, List[str]] = {
    "DIRECTOR": ["read", "investigate", "search", "impact", "map_repo", "exec"],
    "INVESTIGATOR": ["read", "investigate", "search", "impact", "navigate", "exec", "math"],
    "MUTATOR": ["read", "write", "patch", "exec", "investigate", "ci", "git_status", "git_diff"],
    "QA": ["read", "exec", "audit_deliverables", "verify", "ci", "audit_wiring"],
    "EVOLVE_WORKER": ["read", "write", "patch", "exec", "investigate", "recall", "navigate"],
}

# Recovery-only kwarg aliases (e.g. k.read's start_line/end_line -> start/end):
# accepted at runtime for model self-correction, but excluded from the
# advertised schema so models learn the canonical names and payload stays lean.
ALIAS_PARAMS = {
    "read": {"start_line", "end_line"},
}

# Concise parameter descriptions
PARAM_DOCS = {
    "path": "File path in workspace",
    "start": "1-indexed start line",
    "end": "Inclusive end line",
    "content": "Full text content to write",
    "overwrite": "Whether to overwrite existing file",
    "target": "Exact substring to replace",
    "replacement": "New substring content",
    "cmd": "Shell command to execute",
    "timeout": "Timeout in seconds",
    "symbol": "Symbol identifier",
    "pattern": "Search string or regex",
    "query": "Query text",
    "depth": "Graph traversal depth",
    "k": "Max result count",
    "top_k": "Top-k results count",
    "limit": "Max items to return",
    "staged": "Inspect staged git changes",
    "message": "Commit message",
    "files": "List of files to commit",
    "verify_cmd": "Custom verification command",
    "claims": "List of claims to audit",
    "topic": "Search topic",
    "project": "Project name filter",
    "scope": "Verification scope",
    "repo": "Target repository path",
    "entry_point": "Rust entry-point file to audit reachability from",
}


def _clean_description(verb_name: str) -> str:
    """Extract and truncate verb description from canonical registry to <= 120 chars."""
    raw_desc = VERBS.get(verb_name, "")
    if "—" in raw_desc:
        desc = raw_desc.split("—", 1)[1].strip()
    elif " - " in raw_desc:
        desc = raw_desc.split(" - ", 1)[1].strip()
    else:
        desc = getattr(getattr(Kernel, verb_name, None), "__doc__", "") or f"Execute {verb_name} verb"

    # Normalize whitespace
    desc = " ".join(desc.split())
    if len(desc) > 120:
        desc = desc[:117] + "..."
    return desc or f"Execute {verb_name} verb"


def _build_verb_schema(verb_name: str, kernel_cls: type = Kernel) -> Optional[Dict[str, Any]]:
    """Derive OpenAI function schema for a single verb from Kernel introspection."""
    method = getattr(kernel_cls, verb_name, None)
    if method is None or not callable(method):
        return None

    description = _clean_description(verb_name)

    sig = inspect.signature(method)
    properties: Dict[str, Any] = {}
    required: List[str] = []
    alias_params = ALIAS_PARAMS.get(verb_name, frozenset())

    for param_name, param in sig.parameters.items():
        if param_name in ("self", "budget", "kwargs", "args") or param_name in alias_params:
            continue

        param_type = "string"
        ann = param.annotation
        if ann is not inspect.Parameter.empty:
            ann_str = str(ann).lower()
            if "int" in ann_str:
                param_type = "integer"
            elif "bool" in ann_str:
                param_type = "boolean"
            elif "float" in ann_str:
                param_type = "number"
            elif "list" in ann_str:
                param_type = "array"
            elif "dict" in ann_str:
                param_type = "object"

        prop: Dict[str, Any] = {"type": param_type}
        if param_type == "array":
            prop["items"] = {"type": "string"}

        if param_name in PARAM_DOCS:
            prop["description"] = PARAM_DOCS[param_name]

        properties[param_name] = prop

        if param.default is inspect.Parameter.empty:
            required.append(param_name)

    return {
        "type": "function",
        "function": {
            "name": verb_name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


def get_phase_tools(phase: str, kernel: Optional[Kernel] = None) -> List[Dict[str, Any]]:
    """Returns the scoped list of OpenAI function tools for a specific phase."""
    phase_key = phase.upper().replace("-", "_")
    verb_names = PHASE_VERBS.get(phase_key, PHASE_VERBS["MUTATOR"])

    kernel_cls = type(kernel) if kernel is not None else Kernel
    tools = []
    for verb_name in verb_names:
        schema = _build_verb_schema(verb_name, kernel_cls=kernel_cls)
        if schema is not None:
            tools.append(schema)

    return tools[:12]
