"""Reflective Mutator — Generates trace-grounded reflective mutations for skills and plugins."""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from typing import Any

from ..llm import complete
from .invariants import InvariantCheckResult
from .miner import TrajectorySummary


@dataclass(frozen=True)
class MutationCandidate:
    """A proposed mutation for a skill, plugin, or harness guidance."""

    target_name: str
    target_type: str  # "skill", "plugin", "prompt_section"
    original_content: str
    mutated_content: str
    reflection_notes: str
    ast_valid: bool
    metadata: dict[str, Any]


class ReflectiveMutator:
    """Proposes code and recipe mutations grounded in execution traces and invariant violations."""

    @staticmethod
    def mutate_skill_recipe(
        skill_name: str,
        current_recipe: list[dict[str, Any]],
        trajectory: TrajectorySummary,
        invariants_result: InvariantCheckResult | None = None,
    ) -> MutationCandidate:
        """Mutate a skill verb recipe based on failure trace reflections."""
        recipe_str = json.dumps(current_recipe, indent=2)
        violations_str = "\n- ".join(invariants_result.violations) if invariants_result else "None"

        system_prompt = (
            "You are the GKH Reflective Skill Mutator.\n"
            "Analyze the failure trajectory and state invariant violations of a skill.\n"
            "Output ONLY valid JSON in this exact structure:\n"
            "{\n"
            '  "reflection": "Why did the previous recipe fail?",\n'
            '  "improved_recipe": [\n'
            '    {"verb": "verb_name", "args": {"key": "value"}}\n'
            "  ]\n"
            "}"
        )

        user_prompt = (
            f"Skill Name: {skill_name}\n"
            f"Current Recipe:\n{recipe_str}\n\n"
            f"Failure Point: {trajectory.failure_point}\n"
            f"Root Cause Hint: {trajectory.root_cause_hint}\n"
            f"Invariant Violations:\n- {violations_str}\n"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        content, err, _ = complete(messages, max_tokens=2048)
        mutated_recipe = current_recipe
        reflection = "Fallback mutation due to LLM error or unparseable response"

        if not err and content:
            try:
                start = content.find("{")
                end = content.rfind("}")
                if start != -1 and end != -1:
                    parsed = json.loads(content[start : end + 1])
                    if "improved_recipe" in parsed and isinstance(parsed["improved_recipe"], list):
                        mutated_recipe = parsed["improved_recipe"]
                        reflection = parsed.get("reflection", "Evolved via reflective trace analysis")
            except Exception:
                pass

        return MutationCandidate(
            target_name=skill_name,
            target_type="skill",
            original_content=recipe_str,
            mutated_content=json.dumps(mutated_recipe, indent=2),
            reflection_notes=reflection,
            ast_valid=True,
            metadata={"step_count": len(mutated_recipe)},
        )

    @staticmethod
    def mutate_plugin_code(
        plugin_name: str,
        current_code: str,
        trajectory: TrajectorySummary,
        invariants_result: InvariantCheckResult | None = None,
    ) -> MutationCandidate:
        """Mutate Python plugin code based on execution failure traces."""
        violations_str = "\n- ".join(invariants_result.violations) if invariants_result else "None"

        system_prompt = (
            "You are the GKH Reflective Plugin Mutator.\n"
            "Analyze the failure trajectory of a Python plugin module.\n"
            "Contract requirements:\n"
            "1. Must define manifest() -> dict\n"
            "2. Must define VERBS = {'verb': 'usage'}\n"
            "3. Must define verbs with signature: def verb(ctx, *args, budget=400) -> Response\n"
            "4. Zero fakes/stubs (no todo!, no pass, no hardcoded booleans).\n"
            "Output your reasoning in <reflection>...</reflection> followed by the complete Python code in ```python ... ```."
        )

        user_prompt = (
            f"Plugin Name: {plugin_name}\n"
            f"Current Code:\n```python\n{current_code}\n```\n\n"
            f"Failure Point: {trajectory.failure_point}\n"
            f"Root Cause Hint: {trajectory.root_cause_hint}\n"
            f"Invariant Violations:\n- {violations_str}\n"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        content, err, _ = complete(messages, max_tokens=2048)
        mutated_code = current_code
        reflection = "Fallback: preserved current code"
        ast_valid = True

        if not err and content:
            # Extract Python code first
            if "```python" in content:
                c_start = content.find("```python") + len("```python")
                c_end = content.find("```", c_start)
                if c_end != -1:
                    raw_code = content[c_start:c_end].strip()
                    try:
                        ast.parse(raw_code)
                        mutated_code = raw_code
                        ast_valid = True
                    except SyntaxError:
                        ast_valid = False

            # Extract reflection
            if "<reflection>" in content and "</reflection>" in content:
                r_start = content.find("<reflection>") + len("<reflection>")
                r_end = content.find("</reflection>")
                reflection = content[r_start:r_end].strip()
            elif "```python" in content:
                pre_code = content[: content.find("```python")].strip()
                if pre_code:
                    reflection = pre_code[:400]

        return MutationCandidate(
            target_name=plugin_name,
            target_type="plugin",
            original_content=current_code,
            mutated_content=mutated_code,
            reflection_notes=reflection,
            ast_valid=ast_valid,
            metadata={"lines_of_code": len(mutated_code.splitlines())},
        )
