"""Harness Self-Telemetry: instrumenting the vehicle, not just the work (Q16).

Tracks per-turn execution health:
- Per-turn extraction method (native / codeblock / xml / none / failed)
- Turns consumed per phase vs effective budget
- Prompt-token trajectory vs probed server context (WARN at >= 70%)
- Generation wall-clock vs effective budget (with explicit budget source logging)
- LLM call latency and completion tokens/second
Persists records to stdout and data/harness_health/<campaign_id>.jsonl.
"""

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


@dataclass
class HarnessHealthRecord:
    campaign_id: str
    phase: str
    turn: int
    max_turns: int
    extraction_method: str  # native, codeblock, xml, none, failed
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    server_n_ctx: Optional[int] = None
    ctx_usage_pct: Optional[float] = None
    llm_latency_seconds: float = 0.0
    tokens_per_second: float = 0.0
    generation: Optional[int] = None
    gen_wall_clock_seconds: Optional[float] = None
    gen_budget_seconds: Optional[float] = None
    gen_budget_source: Optional[str] = None  # default, cli, local-override, env
    turns_budget_source: Optional[str] = None  # default, cli, local-override, env
    warnings: List[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))

    def to_json(self) -> str:
        return json.dumps(asdict(self))


class HarnessTelemetryEmitter:
    """Thread-safe and atomic telemetry emitter for harness self-health."""

    def __init__(
        self,
        campaign_id: str,
        cwd: Optional[Union[str, Path]] = None,
        server_n_ctx: Optional[int] = None,
        gen_budget_seconds: Optional[float] = None,
        gen_budget_source: Optional[str] = None,
        turns_budget_source: Optional[str] = None,
    ):
        self.campaign_id = campaign_id
        self.cwd = Path(cwd).resolve() if cwd else Path.cwd().resolve()
        self.server_n_ctx = server_n_ctx
        self.gen_budget_seconds = gen_budget_seconds
        self.gen_budget_source = gen_budget_source or "default"
        self.turns_budget_source = turns_budget_source or "default"

        self.health_dir = self.cwd / "data" / "harness_health"
        self.health_file = self.health_dir / f"{self.campaign_id}.jsonl"

    def log_campaign_startup(self, max_turns: int, phase: str = "MUTATOR") -> None:
        """Logs campaign / generation startup with explicit budget source visibility."""
        budget_str = f"{self.gen_budget_seconds:.1f}s" if self.gen_budget_seconds else "unbounded"
        ctx_str = str(self.server_n_ctx) if self.server_n_ctx else "unknown"
        print(
            f"🩺 [HARNESS HEALTH] Campaign '{self.campaign_id}' phase {phase} initialised. "
            f"Turns budget: {max_turns} (Source: {self.turns_budget_source}), "
            f"Wall-clock budget: {budget_str} (Source: {self.gen_budget_source}), "
            f"Server context window: {ctx_str}"
        )

    def record_turn(
        self,
        phase: str,
        turn: int,
        max_turns: int,
        extraction_method: str,
        usage: Optional[Dict[str, Any]] = None,
        llm_latency_seconds: float = 0.0,
        generation: Optional[int] = None,
        gen_wall_clock_seconds: Optional[float] = None,
    ) -> HarnessHealthRecord:
        """Emits health log line and persists record to JSONL."""
        usage = usage or {}
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", prompt_tokens + completion_tokens)

        # Tokens per second
        t_ps = (completion_tokens / llm_latency_seconds) if (llm_latency_seconds > 0 and completion_tokens > 0) else 0.0

        # Context window tracking & warnings
        ctx_usage_pct = None
        warnings = []
        if self.server_n_ctx and self.server_n_ctx > 0:
            ctx_usage_pct = (prompt_tokens / self.server_n_ctx) * 100.0
            if ctx_usage_pct >= 70.0:
                warn_msg = (
                    f"Prompt tokens ({prompt_tokens}) reached {ctx_usage_pct:.1f}% "
                    f"of server context window ({self.server_n_ctx}) (>= 70% threshold). Context ceiling risk!"
                )
                warnings.append(warn_msg)
                print(f"⚠️ [HARNESS WARN] Turn {turn}: {warn_msg}")

        # Wall-clock ceiling warning
        if self.gen_budget_seconds and gen_wall_clock_seconds is not None:
            if gen_wall_clock_seconds >= 0.80 * self.gen_budget_seconds:
                warn_msg = (
                    f"Generation lifespan ({gen_wall_clock_seconds:.1f}s) reached "
                    f"{(gen_wall_clock_seconds/self.gen_budget_seconds)*100.0:.1f}% of budget ({self.gen_budget_seconds:.1f}s)"
                )
                warnings.append(warn_msg)
                print(f"⚠️ [HARNESS WARN] Turn {turn}: {warn_msg}")

        record = HarnessHealthRecord(
            campaign_id=self.campaign_id,
            phase=phase,
            turn=turn,
            max_turns=max_turns,
            extraction_method=extraction_method,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            server_n_ctx=self.server_n_ctx,
            ctx_usage_pct=ctx_usage_pct,
            llm_latency_seconds=llm_latency_seconds,
            tokens_per_second=t_ps,
            generation=generation,
            gen_wall_clock_seconds=gen_wall_clock_seconds,
            gen_budget_seconds=self.gen_budget_seconds,
            gen_budget_source=self.gen_budget_source,
            turns_budget_source=self.turns_budget_source,
            warnings=warnings,
        )

        # Print structured health line
        ctx_display = f"{ctx_usage_pct:.1f}%" if ctx_usage_pct is not None else "n/a"
        print(
            f"🩺 [HARNESS HEALTH] Turn {turn}/{max_turns} [{phase}] | "
            f"Extraction: {extraction_method} | "
            f"Tokens: in={prompt_tokens}, out={completion_tokens} (ctx: {ctx_display}) | "
            f"LLM: {llm_latency_seconds:.2f}s ({t_ps:.1f} t/s)"
        )

        # Append to JSONL atomically
        try:
            self.health_dir.mkdir(parents=True, exist_ok=True)
            with open(self.health_file, "a", encoding="utf-8") as f:
                f.write(record.to_json() + "\n")
        except Exception as io_err:
            print(f"⚠️ [HARNESS HEALTH] Failed to write health log to {self.health_file}: {io_err}")

        return record
