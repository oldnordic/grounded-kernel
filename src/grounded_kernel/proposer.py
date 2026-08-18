"""Proposer — meta-agent hypothesis generation."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from .digester import _digest_key
from .llm import complete
from .receipts import parse_tool_json
from .responses import Response, make_response

if TYPE_CHECKING:
    from .kernel import Kernel


def fetch_digest(kernel: Kernel, digest_id: str) -> tuple[dict[str, Any] | None, list]:
    """Fetch a digest from the atheneum DB."""
    out_receipts: list = []
    if not kernel._atheneum_db.exists():
        return None, out_receipts
        
    receipt = kernel._run(
        [
            "atheneum",
            "memory-get",
            str(kernel._atheneum_db),
            _digest_key(digest_id),
            "--scope",
            "session",
        ],
        out_receipts,
    )
    if receipt.returncode != 0:
        return None, out_receipts
    parsed = parse_tool_json(receipt.stdout)
    if not parsed:
        return None, out_receipts
    items = parsed.get("items", [])
    if not items:
        return None, out_receipts
    content_str = items[0].get("data", {}).get("content")
    if not content_str:
        return None, out_receipts
    try:
        return json.loads(content_str), out_receipts
    except json.JSONDecodeError:
        return None, out_receipts


def propose_edits(kernel: Kernel, digest_id: str, budget: int = 400) -> Response:
    """Consume a failure digest and propose skill/harness edits."""
    digest, fetch_receipts = fetch_digest(kernel, digest_id)
    out_receipts = list(fetch_receipts)
    
    if not digest:
        return make_response("propose_edits", {"error": f"digest {digest_id!r} not found"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        
    categories = digest.get("categories", [])
    if not categories:
        return make_response("propose_edits", {"status": "no_categories"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        
    system_prompt = (
        "You are the GKH Proposer. Analyze failure categories and propose ONE new skill or edit.\n"
        "Output ONLY valid JSON containing:\n"
        "{\n"
        '  "skill_name": "name_of_skill",\n'
        '  "recipe": [{"verb": "verb_name", "args": {}}],\n'
        '  "manifest": {\n'
        '    "edited_components": ["file/symbol"],\n'
        '    "intended_effect": "description",\n'
        '    "expected_regressions": "none - justification..."\n'
        "  }\n"
        "}"
    )
    user_prompt = "Failure categories:\n" + json.dumps(categories)
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]
    
    content, err, _ = complete(messages, max_tokens=500)
    
    proposal = None
    degraded = False
    if err or not content:
        degraded = True
    else:
        try:
            start = content.find("{")
            end = content.rfind("}")
            if start != -1 and end != -1:
                proposal = json.loads(content[start:end+1])
                
                manifest = proposal.get("manifest", {})
                regs = str(manifest.get("expected_regressions", "")).strip().lower()
                if regs == "none":
                    degraded = True # Explicit 'none' requires justification
            else:
                degraded = True
        except json.JSONDecodeError:
            degraded = True
            
    if degraded or not proposal:
        first_cat = categories[0]
        safe_key = first_cat["cluster_key"].replace(":", "_").replace(" ", "_")
        skill_name = f"auto_fix_{safe_key}"
        proposal = {
            "skill_name": skill_name,
            "recipe": [{"verb": "investigate", "args": {"symbol": "AgentLoop"}}],
            "manifest": {
                "edited_components": [first_cat["cluster_key"]],
                "intended_effect": f"Address {first_cat['label']}",
                "expected_regressions": "none - degraded mode fallback rule",
                "degraded_mode": True
            }
        }
    
    learn_resp = kernel.learn_skill(
        name=proposal["skill_name"],
        recipe=proposal.get("recipe", []),
        receipts=out_receipts,
        budget=budget
    )
    
    out_receipts.extend(learn_resp.provenance.commands)
    
    payload = {
        "proposal_status": "submitted",
        "degraded_mode": degraded,
        "skill_name": proposal["skill_name"],
        "manifest": proposal.get("manifest", {}),
        "learn_skill_payload": learn_resp.payload
    }
    
    return make_response("propose_edits", payload, out_receipts, kernel._dbs(), kernel._git_head, budget)
