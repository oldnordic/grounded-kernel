"""Skills — the model writes its own verbs."""

from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .receipts import CommandReceipt, parse_tool_json
from .responses import make_response

if TYPE_CHECKING:
    from .kernel import Kernel


def _skill_key(name: str) -> str:
    return f"skill_{name}"


def _hash_receipt(receipt: CommandReceipt | dict) -> str:
    """Compute a deterministic hash for a command receipt."""
    if isinstance(receipt, CommandReceipt):
        d = receipt.to_dict()
    else:
        d = receipt

    # Use sort_keys=True and compact separators to ensure a canonical JSON representation
    canonical = json.dumps(d, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _fetch_skill(kernel: Kernel, name: str) -> tuple[dict | None, CommandReceipt | None]:
    if not kernel._atheneum_db.exists():
        return None, None
    receipts: list = []
    receipt = kernel._run(
        [
            "atheneum",
            "memory-get",
            str(kernel._atheneum_db),
            _skill_key(name),
            "--scope",
            "session",
        ],
        receipts,
    )
    if receipt.returncode != 0:
        return None, receipt
    parsed = parse_tool_json(receipt.stdout)
    if not parsed:
        return None, receipt
    items = parsed.get("items", [])
    if not items:
        return None, receipt
    content_str = items[0].get("data", {}).get("content")
    if not content_str:
        return None, receipt
    try:
        skill = json.loads(content_str)
        if isinstance(skill, dict):
            return skill, receipt
    except json.JSONDecodeError:
        pass
    return None, receipt


def _store_skill(kernel: Kernel, name: str, skill: dict, out_receipts: list) -> bool:
    if not kernel._atheneum_db.exists():
        return False
    store_receipt = kernel._run(
        [
            "atheneum",
            "memory-store",
            str(kernel._atheneum_db),
            _skill_key(name),
            json.dumps(skill),
            "--scope",
            "session",
        ],
        out_receipts,
    )
    return store_receipt.returncode == 0


def learn_skill(kernel: Kernel, name: str, recipe: list[dict], receipts: list, budget: int = 400):
    out_receipts = []
    for step in recipe:
        verb = step.get("verb")
        if not verb:
            return make_response("learn_skill", {"error": "recipe step missing 'verb'"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        if "." in verb:
            plugin_name, plugin_verb = verb.split(".", 1)
            if plugin_name not in kernel.plugins.listing():
                return make_response("learn_skill", {"error": f"unknown plugin {plugin_name!r} in verb {verb!r}"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
            try:
                p = kernel.plugin(plugin_name)
                if plugin_verb not in p.verbs:
                    return make_response("learn_skill", {"error": f"unknown plugin verb {verb!r}"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
            except Exception as e:
                return make_response("learn_skill", {"error": f"failed to load plugin {plugin_name!r}: {e}"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
        else:
            if verb not in kernel.verbs:
                return make_response("learn_skill", {"error": f"unknown kernel verb {verb!r}"}, out_receipts, kernel._dbs(), kernel._git_head, budget)

    skill = {
        "name": name,
        "recipe": recipe,
        "status": "disabled_until_verified",
        "provenance": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "model-authored"
        },
        "confidence": 0.3,
        "motivation_receipts": [_hash_receipt(r) for r in receipts]
    }
    success = _store_skill(kernel, name, skill, out_receipts)
    if not success:
        return make_response("learn_skill", {"available": False, "error": "atheneum CLI failed or missing"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
    
    return make_response("learn_skill", {"learned": True, "name": name, "status": skill["status"]}, out_receipts, kernel._dbs(), kernel._git_head, budget)


def verify_skill(kernel: Kernel, name: str, budget: int = 400):
    skill, receipt = _fetch_skill(kernel, name)
    out_receipts = [receipt] if receipt else []
    if not skill:
        return make_response("verify_skill", {"error": f"skill {name!r} not found or atheneum unavailable"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
    
    recipe_receipts = []
    success = True
    failure_receipt = None

    for step in skill.get("recipe", []):
        verb = step["verb"]
        args = step.get("args", {})
        try:
            if "." in verb:
                plugin_name, plugin_verb = verb.split(".", 1)
                res = getattr(getattr(kernel.plugins, plugin_name), plugin_verb)(**args)
            else:
                res = getattr(kernel, verb)(**args)
            
            recipe_receipts.extend(res.provenance.commands)
            if "error" in res.payload or res.payload.get("status") == "error":
                success = False
                failure_receipt = res.provenance.commands[-1] if res.provenance.commands else None
                break
        except Exception as e:
            success = False
            break

    if success:
        skill["status"] = "verified"
        # One passing verification is evidence, not certainty: 0.8, not 1.0.
        skill["confidence"] = 0.8
        skill["last_verified"] = datetime.now(timezone.utc).isoformat()
        skill["verification_receipts"] = [_hash_receipt(r) for r in recipe_receipts]
        skill.pop("needs_revision", None)
        skill.pop("failure_receipt", None)
    else:
        skill["needs_revision"] = True
        skill["failure_receipt"] = _hash_receipt(failure_receipt) if failure_receipt else None

    _store_skill(kernel, name, skill, out_receipts)
    
    return make_response(
        "verify_skill",
        {
            "name": name,
            "status": skill["status"],
            "success": success,
            "needs_revision": skill.get("needs_revision", False)
        },
        out_receipts + recipe_receipts,
        kernel._dbs(),
        kernel._git_head,
        budget
    )


def verify_recipe_candidate(kernel: Kernel, recipe_content, eval_tasks: list[dict] | None = None, budget: int = 400):
    """Verify a proposed skill recipe directly, without reading registered skill state."""
    out_receipts = []
    if isinstance(recipe_content, str):
        try:
            parsed = json.loads(recipe_content)
        except json.JSONDecodeError as exc:
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe JSON parse failed: {exc}"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
    else:
        parsed = recipe_content

    if isinstance(parsed, dict):
        recipe = parsed.get("steps")
    else:
        recipe = parsed
    if not isinstance(recipe, list) or not recipe:
        return make_response(
            "verify_recipe_candidate",
            {"status": "failed", "success": False, "error": "recipe must be a non-empty list or dict with non-empty steps"},
            out_receipts,
            kernel._dbs(),
            kernel._git_head,
            budget,
        )

    executed = 0
    for idx, step in enumerate(recipe):
        if not isinstance(step, dict):
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe step {idx} must be an object"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
        verb = step.get("verb")
        args = step.get("args", {})
        if not isinstance(verb, str) or not verb:
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe step {idx} missing verb"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
        if not isinstance(args, dict):
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe step {idx} args must be an object"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
        try:
            if "." in verb:
                plugin_name, plugin_verb = verb.split(".", 1)
                if plugin_name not in kernel.plugins.listing():
                    return make_response(
                        "verify_recipe_candidate",
                        {"status": "failed", "success": False, "error": f"unknown plugin {plugin_name!r} in verb {verb!r}"},
                        out_receipts,
                        kernel._dbs(),
                        kernel._git_head,
                        budget,
                    )
                plugin = kernel.plugin(plugin_name)
                if plugin_verb not in plugin.verbs:
                    return make_response(
                        "verify_recipe_candidate",
                        {"status": "failed", "success": False, "error": f"unknown plugin verb {verb!r}"},
                        out_receipts,
                        kernel._dbs(),
                        kernel._git_head,
                        budget,
                    )
                res = getattr(plugin, plugin_verb)(**args)
            else:
                if verb not in kernel.verbs:
                    return make_response(
                        "verify_recipe_candidate",
                        {"status": "failed", "success": False, "error": f"unknown kernel verb {verb!r}"},
                        out_receipts,
                        kernel._dbs(),
                        kernel._git_head,
                        budget,
                    )
                res = getattr(kernel, verb)(**args)
        except Exception as exc:
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe step {idx} raised {type(exc).__name__}: {exc}"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
        out_receipts.extend(res.provenance.commands)
        if "error" in res.payload or res.payload.get("status") == "error":
            return make_response(
                "verify_recipe_candidate",
                {"status": "failed", "success": False, "error": f"recipe step {idx} returned error payload"},
                out_receipts,
                kernel._dbs(),
                kernel._git_head,
                budget,
            )
        executed += 1

    return make_response(
        "verify_recipe_candidate",
        {"status": "passed", "success": True, "steps_executed": executed, "eval_tasks": len(eval_tasks or [])},
        out_receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )


def get_skill(kernel: Kernel, name: str, budget: int = 400):
    skill, receipt = _fetch_skill(kernel, name)
    if receipt is None:
        return make_response("get_skill", {"available": False, "error": "atheneum unavailable"}, [], kernel._dbs(), kernel._git_head, budget)

    out_receipts = [receipt]
    if not skill:
        return make_response("get_skill", {"available": True, "found": False, "name": name}, out_receipts, kernel._dbs(), kernel._git_head, budget)

    payload = {
        "available": True,
        "found": True,
        "name": skill.get("name"),
        "status": skill.get("status"),
        "confidence": skill.get("confidence"),
        "last_verified": skill.get("last_verified"),
    }
    if skill.get("status") != "verified":
        payload["hypothesis"] = True
    return make_response("get_skill", payload, out_receipts, kernel._dbs(), kernel._git_head, budget)


def list_skills(kernel: Kernel, budget: int = 400):
    if not kernel._atheneum_db.exists():
        return make_response("list_skills", {"available": False, "error": "atheneum unavailable"}, [], kernel._dbs(), kernel._git_head, budget)
    
    receipts: list = []
    receipt = kernel._run(
        [
            "atheneum",
            "memory-list",
            str(kernel._atheneum_db),
            "--scope",
            "session",
            "--limit",
            "10000",
        ],
        receipts,
    )
    if receipt.returncode != 0:
        return make_response("list_skills", {"available": True, "error": "failed to list memory"}, receipts, kernel._dbs(), kernel._git_head, budget)
    
    parsed = parse_tool_json(receipt.stdout)
    if not parsed:
        return make_response("list_skills", {"available": True, "error": "failed to parse memory list"}, receipts, kernel._dbs(), kernel._git_head, budget)

    skills = []
    for item in parsed.get("items", []):
        key = item.get("name", "")
        if key.startswith("skill_"):
            try:
                skill_data = json.loads(item.get("data", {}).get("content", "{}"))
                is_verified = skill_data.get("status") == "verified"
                s = {
                    "name": skill_data.get("name"),
                    "status": skill_data.get("status"),
                    "confidence": skill_data.get("confidence"),
                    "last_verified": skill_data.get("last_verified")
                }
                if not is_verified:
                    s["hypothesis"] = True
                skills.append(s)
            except json.JSONDecodeError:
                pass

    payload = {
        "available": True,
        "skills": skills,
        "count": len(skills)
    }
    return make_response("list_skills", payload, receipts, kernel._dbs(), kernel._git_head, budget)


def run_skill(kernel: Kernel, name: str, budget: int = 400):
    skill, receipt = _fetch_skill(kernel, name)
    out_receipts = [receipt] if receipt else []
    
    if not skill:
        return make_response("run_skill", {"error": f"skill {name!r} not found"}, out_receipts, kernel._dbs(), kernel._git_head, budget)
    
    if skill.get("status") != "verified":
        return make_response(
            "run_skill",
            {
                "error": f"refusing to run unverified skill {name!r}",
                "status": skill.get("status"),
                "guidance": f"call k.verify_skill({name!r}) to verify it first"
            },
            out_receipts, kernel._dbs(), kernel._git_head, budget
        )

    success = True
    composed_payload = {"skill": name, "steps": []}

    for i, step in enumerate(skill.get("recipe", [])):
        verb = step["verb"]
        args = step.get("args", {})
        try:
            if "." in verb:
                plugin_name, plugin_verb = verb.split(".", 1)
                res = getattr(getattr(kernel.plugins, plugin_name), plugin_verb)(**args)
            else:
                res = getattr(kernel, verb)(**args)
            
            out_receipts.extend(res.provenance.commands)
            
            step_result = {
                "step_index": i,
                "verb": verb,
                "payload": res.payload
            }
            composed_payload["steps"].append(step_result)

            if "error" in res.payload or res.payload.get("status") == "error":
                success = False
                composed_payload["error"] = f"step {i} ({verb}) failed"
                break
        except Exception as e:
            success = False
            composed_payload["error"] = f"step {i} ({verb}) raised {type(e).__name__}: {e}"
            break

    composed_payload["success"] = success
    return make_response("run_skill", composed_payload, out_receipts, kernel._dbs(), kernel._git_head, budget)
