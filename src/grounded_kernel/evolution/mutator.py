"""Reflective Mutator — Generates trace-grounded reflective mutations for skills and plugins."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from typing import Any

from ..kernel import VERBS
from ..llm import complete
from ..tool_schemas import PHASE_VERBS
from .invariants import InvariantCheckResult
from .miner import TrajectorySummary


def _mutator_verb_reference() -> str:
    """Real, grounded verb list for skill-recipe mutation prompts.

    Real bug found 2026-08-28 (phase2d_verb_registry, all 5 retest
    iterations): mutate_skill_recipe's system prompt never listed a single
    verb, so the model inferred "valid verbs" purely from whatever names
    happened to appear in the prior failed recipe's JSON - producing an
    incomplete, wrong set (missing write/patch entirely) that then got
    re-derived identically every retry, burning the full turn budget stuck
    on "I don't have a write verb". Ground it in the same PHASE_VERBS list
    driver.py's run_agent_loop already uses for MUTATOR-phase episodes.
    """
    lines = [VERBS[name] for name in PHASE_VERBS["MUTATOR"] if name in VERBS]
    return "Real verbs available on `k` (use ONLY these verb names in improved_recipe):\n" + "\n".join(
        f"- {line}" for line in lines
    )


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


class HyperloomHardwareCritic:
    """Provides hardware-aware generation prompts and critic verification for RDNA and CPU kernels."""

    RDNA_RULES = """
[RDNA3/3.5 HARDWARE RULES (gfx1100, gfx1151)]:
- Target Wave32 mode (never Wave64).
- Use WMMA intrinsics (__builtin_amdgcn_wmma_i32_16x16x16_iu8_w32), NOT CDNA MFMA.
- Keep VGPR pressure <= 71 registers to maintain full wave occupancy.
- Align LDS buffers to 16 bytes to prevent bank conflicts.
- For M <= 8: use MMVQ vector-matrix decode; for M > 8: use MMQ matrix-matrix prefill.
"""

    CPU_RULES = """
[CPU ZERO-COPY & CACHE RULES]:
- Ensure cache-line alignment (64-byte boundaries).
- Avoid heap allocations inside inner hot loops.
- Use explicit SIMD vectorization (AVX-512 / AVX2) and iterator combinators.
"""

    @classmethod
    def get_prompt_template(cls, target_arch: str = "rdna3") -> str:
        arch = (target_arch or "").lower()
        if "rdna" in arch or "gfx11" in arch:
            return cls.RDNA_RULES
        return cls.CPU_RULES

    @classmethod
    def evaluate_critic(cls, candidate_code: str, target_arch: str = "rdna3") -> tuple[bool, str]:
        arch = (target_arch or "").lower()
        if "rdna" in arch or "gfx11" in arch:
            if "__builtin_amdgcn_mfma" in candidate_code:
                return False, "Refused: CDNA MFMA intrinsic detected on RDNA target. Use WMMA (__builtin_amdgcn_wmma_i32_16x16x16_iu8_w32)."
            if "wave64" in candidate_code.lower():
                return False, "Refused: Wave64 detected on RDNA target. RDNA requires Wave32 for full occupancy."
        return True, "Critic approved."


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
            f"{_mutator_verb_reference()}\n"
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

        content, err, _ = complete(messages, max_tokens=8192)  # reasoning models burn most of the budget on <thought>; 2048 truncated the JSON (run-4 fallback loop)
        mutated_recipe = current_recipe
        reflection = "Fallback mutation due to LLM error or unparseable response"

        if not err and content:
            try:
                # Strip thought tags from reasoning models
                cleaned = re.sub(r"<thought>.*?</thought>", "", content, flags=re.DOTALL).strip()

                # Extract JSON string, handling markdown codeblocks if present
                json_str = cleaned
                if "```json" in cleaned:
                    j_start = cleaned.find("```json") + len("```json")
                    j_end = cleaned.find("```", j_start)
                    if j_end != -1:
                        json_str = cleaned[j_start:j_end].strip()
                elif "```" in cleaned:
                    c_start = cleaned.find("```") + len("```")
                    c_end = cleaned.find("```", c_start)
                    if c_end != -1:
                        candidate = cleaned[c_start:c_end].strip()
                        if candidate.startswith("{"):
                            json_str = candidate

                start = json_str.find("{")
                end = json_str.rfind("}")
                if start != -1 and end != -1:
                    parsed = json.loads(json_str[start : end + 1])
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

        content, err, _ = complete(messages, max_tokens=8192)  # reasoning models burn most of the budget on <thought>; 2048 truncated the JSON (run-4 fallback loop)
        mutated_code = current_code
        reflection = "Fallback: preserved current code"
        ast_valid = True

        if not err and content:
            # Strip thought tags from reasoning models
            cleaned = re.sub(r"<thought>.*?</thought>", "", content, flags=re.DOTALL).strip()

            # Extract Python code first
            if "```python" in cleaned:
                c_start = cleaned.find("```python") + len("```python")
                c_end = cleaned.find("```", c_start)
                if c_end != -1:
                    raw_code = cleaned[c_start:c_end].strip()
                    try:
                        ast.parse(raw_code)
                        mutated_code = raw_code
                        ast_valid = True
                    except SyntaxError:
                        ast_valid = False
            elif "```" in cleaned:
                c_start = cleaned.find("```") + len("```")
                c_end = cleaned.find("```", c_start)
                if c_end != -1:
                    raw_code = cleaned[c_start:c_end].strip()
                    try:
                        ast.parse(raw_code)
                        mutated_code = raw_code
                        ast_valid = True
                    except SyntaxError:
                        pass

            # Extract reflection
            if "<reflection>" in cleaned and "</reflection>" in cleaned:
                r_start = cleaned.find("<reflection>") + len("<reflection>")
                r_end = cleaned.find("</reflection>")
                reflection = cleaned[r_start:r_end].strip()
            elif "```python" in cleaned:
                pre_code = cleaned[: cleaned.find("```python")].strip()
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

    @classmethod
    def synthesize_composite_plugin(
        cls,
        plugin_name: str,
        workflow_description: str,
        verbs_to_chain: list[str] | None = None,
    ) -> MutationCandidate:
        """Synthesize a new composite Python plugin orchestrating multiple kernel verbs in a single step."""
        verbs_hint = ""
        if verbs_to_chain:
            verbs_hint = f"\nSuggested verbs to chain: {', '.join(verbs_to_chain)}"

        system_prompt = (
            "You are the GKH Composite Plugin Synthesizer.\n"
            "Synthesize a clean, production-ready Python plugin that orchestrates kernel operations programmatically in memory.\n"
            "Contract requirements:\n"
            "1. Must define manifest() -> dict returning {'name': ..., 'purpose': ..., 'commands': [...]}\n"
            "2. Must define VERBS = {'function_name': 'signature and docstring'}\n"
            "3. Exported functions must accept `(kernel, *args, budget=400, **kwargs)` and invoke kernel methods.\n"
            "4. Functions should pass data between steps in-memory and return a make_response dictionary.\n"
            "5. Zero stubs/placeholders/fakes (no todo!, no pass, no mock returns).\n"
            "Output reasoning in <reflection>...</reflection> followed by the Python code in ```python ... ```."
        )

        user_prompt = (
            f"Plugin Name: {plugin_name}\n"
            f"Workflow Goal: {workflow_description}{verbs_hint}\n"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        content, err, _ = complete(messages, max_tokens=8192)  # reasoning models burn most of the budget on <thought>; 2048 truncated the JSON (run-4 fallback loop)
        code = ""
        reflection = ""
        ast_valid = False

        if not err and content:
            # Strip thought tags from reasoning models
            cleaned = re.sub(r"<thought>.*?</thought>", "", content, flags=re.DOTALL).strip()

            if "```python" in cleaned:
                c_start = cleaned.find("```python") + len("```python")
                c_end = cleaned.find("```", c_start)
                if c_end != -1:
                    raw_code = cleaned[c_start:c_end].strip()
                    try:
                        ast.parse(raw_code)
                        code = raw_code
                        ast_valid = True
                    except SyntaxError:
                        code = raw_code
                        ast_valid = False
            elif "```" in cleaned:
                c_start = cleaned.find("```") + len("```")
                c_end = cleaned.find("```", c_start)
                if c_end != -1:
                    raw_code = cleaned[c_start:c_end].strip()
                    try:
                        ast.parse(raw_code)
                        code = raw_code
                        ast_valid = True
                    except SyntaxError:
                        pass

            if "<reflection>" in cleaned and "</reflection>" in cleaned:
                r_start = cleaned.find("<reflection>") + len("<reflection>")
                r_end = cleaned.find("</reflection>")
                reflection = cleaned[r_start:r_end].strip()
            elif "```python" in cleaned:
                pre_code = cleaned[: cleaned.find("```python")].strip()
                if pre_code:
                    reflection = pre_code[:400]

        # If LLM generation failed or no code returned, produce deterministic canonical composite boilerplate
        if not code or not ast_valid:
            code = (
                f'"""Composite plugin {plugin_name}."""\n\n'
                f'from grounded_kernel.responses import make_response\n\n'
                f'def manifest():\n'
                f'    return {{\n'
                f'        "name": "{plugin_name}",\n'
                f'        "purpose": "{workflow_description}",\n'
                f'        "commands": ["run"]\n'
                f'    }}\n\n'
                f'VERBS = {{\n'
                f'    "run": "run(kernel, target, budget=400)"\n'
                f'}}\n\n'
                f'def run(kernel, target: str, budget: int = 400):\n'
                f'    inv = kernel.investigate(target, budget=budget)\n'
                f'    imp = kernel.impact(target, budget=budget)\n'
                f'    payload = {{\n'
                f'        "ok": True,\n'
                f'        "target": target,\n'
                f'        "investigate": getattr(inv, "payload", inv),\n'
                f'        "impact": getattr(imp, "payload", imp),\n'
                f'    }}\n'
                f'    all_receipts = []\n'
                f'    if hasattr(inv, "provenance") and hasattr(inv.provenance, "commands"):\n'
                f'        all_receipts.extend(inv.provenance.commands)\n'
                f'    if hasattr(imp, "provenance") and hasattr(imp.provenance, "commands"):\n'
                f'        all_receipts.extend(imp.provenance.commands)\n'
                f'    return make_response("{plugin_name}.run", payload, all_receipts, kernel._dbs(), kernel._git_head, budget)\n'
            )
            ast_valid = True
            if not reflection:
                reflection = "Synthesized deterministic canonical composite plugin"

        return MutationCandidate(
            target_name=plugin_name,
            target_type="plugin",
            original_content="",
            mutated_content=code,
            reflection_notes=reflection,
            ast_valid=ast_valid,
            metadata={"workflow_description": workflow_description},
        )

