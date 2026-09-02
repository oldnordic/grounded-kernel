"""Typed endpoint connector with iGPU/NPU routing.

Realizes the 2026-08-26 Strix Halo micro-router plan: health, props, chat, and
a real speed probe per endpoint, plus a Router that picks iGPU vs NPU. Stdlib
only - GKH is zero-dependency by design. Honest unavailability throughout:
nothing raises on connection failure, callers get available=False + reason.
"""

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional

from .llm import probe_server_props

ROUTES = ("igpu", "npu")


@dataclass
class Endpoint:
    base_url: str
    name: str
    route: str  # "igpu" | "npu"

    def __post_init__(self):
        if self.route not in ROUTES:
            raise ValueError(f"route must be one of {ROUTES}, got {self.route!r}")
        self.base_url = self.base_url.rstrip("/")

    @property
    def root_url(self) -> str:
        for suffix in ("/v1beta", "/v1"):
            if self.base_url.lower().endswith(suffix):
                return self.base_url[: -len(suffix)]
        return self.base_url


@dataclass
class HealthReport:
    available: bool
    status: Optional[int]
    latency_ms: float
    reason: Optional[str] = None


@dataclass
class ChatResult:
    content: Optional[str]
    reasoning: Optional[str]
    usage: Optional[dict]
    finish_reason: Optional[str]
    tokens_per_second: float
    latency_seconds: float
    error: Optional[dict] = None


@dataclass
class ProbeResult:
    available: bool
    health: HealthReport
    tokens_per_second: Optional[float]
    completion_tokens: Optional[int]
    latency_seconds: float
    reason: Optional[str] = None


class RouteError(Exception):
    """No endpoint qualified; .reasons maps endpoint name -> why it was skipped."""

    def __init__(self, reasons: dict):
        self.reasons = dict(reasons)
        super().__init__(f"no endpoint qualifies: {self.reasons}")


def _get_json(url: str, timeout: float):
    """GET url; return (status, parsed_json). Raises on transport failure."""
    req = urllib.request.Request(url, headers={"User-Agent": "grounded-kernel/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def health(ep: Endpoint, timeout: float = 5) -> HealthReport:
    """Try {root}/health, {base_url}/health, then {base_url}/models as liveness
    fallback. Never raises on connection failure.

    The /models fallback exists because FastFlowLM (NPU route) has no /health
    at all (404 on both layouts, live-verified 2026-09-02) but does serve its
    OpenAI model list — a 200 there proves the server is up and talking."""
    urls = [f"{ep.root_url}/health"]
    if ep.root_url != ep.base_url:
        urls.append(f"{ep.base_url}/health")
    urls.append(f"{ep.base_url}/models")
    t0 = time.time()
    last_reason = None
    for url in urls:
        try:
            status, _ = _get_json(url, timeout)
            return HealthReport(status == 200, status, (time.time() - t0) * 1000,
                                None if status == 200 else f"HTTP {status} from {url}")
        except Exception as e:
            last_reason = f"{type(e).__name__}: {e}"
    return HealthReport(False, None, (time.time() - t0) * 1000, last_reason)


def props(ep: Endpoint, timeout: float = 5) -> Optional[dict]:
    """The server /props document (shared F5-aware probe from llm.py)."""
    return probe_server_props(ep.base_url, timeout=timeout)


def context_window(ep: Endpoint, timeout: float = 5) -> Optional[int]:
    """n_ctx from /props, or None when the server does not report it."""
    data = props(ep, timeout=timeout)
    if not data:
        return None
    n_ctx = data.get("default_generation_settings", {}).get("n_ctx") or data.get("n_ctx")
    return n_ctx if isinstance(n_ctx, int) else None


def chat(ep: Endpoint, messages: list, timeout: float = 300, **kw) -> ChatResult:
    """OpenAI chat/completions. Passes reasoning_effort / chat_template_kwargs
    and any other request fields through verbatim. Measures decode tok/s from
    wall clock (usage carries no timing). Never raises on transport failure."""
    data = {"messages": messages, **kw}
    data.setdefault("model", os.environ.get("GKH_LLM_MODEL", ""))
    req = urllib.request.Request(
        f"{ep.base_url}/chat/completions",
        headers={"Content-Type": "application/json", "User-Agent": "grounded-kernel/1.0"},
        data=json.dumps(data).encode("utf-8"),
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return ChatResult(None, None, None, None, 0.0, time.time() - t0,
                          {"error": f"{type(e).__name__}: {e}"})
    lat = max(0.001, time.time() - t0)
    choice = (body.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = body.get("usage")
    comp = usage.get("completion_tokens", 0) if isinstance(usage, dict) else 0
    tps = comp / lat if comp > 0 else 0.0
    return ChatResult(msg.get("content"), msg.get("reasoning_content"), usage,
                      choice.get("finish_reason"), tps, lat)


def speed_probe(ep: Endpoint, max_tokens: int = 32, timeout: float = 60) -> ProbeResult:
    """Health AND serving health: a /health 200 says nothing about decode speed
    (2026-08-24 distillation: healthy /health at 300x slowdown under silent
    spill). A tiny timed generation measures the real tok/s alongside."""
    h = health(ep)
    if not h.available:
        return ProbeResult(False, h, None, None, 0.0, f"health: {h.reason}")
    r = chat(ep, [{"role": "user", "content": "ping"}], max_tokens=max_tokens, timeout=timeout)
    if r.error:
        return ProbeResult(False, h, None, None, r.latency_seconds, r.error["error"])
    comp = r.usage.get("completion_tokens") if isinstance(r.usage, dict) else None
    if not comp:
        return ProbeResult(True, h, None, None, r.latency_seconds,
                           "generation succeeded but usage lacked completion_tokens; tok/s unmeasured")
    return ProbeResult(True, h, comp / max(0.001, r.latency_seconds), comp, r.latency_seconds)


class Router:
    """Picks among typed endpoints. NPU endpoints come from STRIX_NPU_BASE_URL
    or explicit construction - FastFlowLM chooses ports dynamically, so no port
    is ever hardcoded here."""

    def __init__(self, endpoints: list):
        self.endpoints = list(endpoints)

    @classmethod
    def from_env(cls) -> "Router":
        eps = []
        igpu_url = os.environ.get("GKH_LLM_BASE_URL")
        if igpu_url:
            eps.append(Endpoint(igpu_url, "env-igpu", "igpu"))
        npu_url = os.environ.get("STRIX_NPU_BASE_URL")
        if npu_url:
            eps.append(Endpoint(npu_url, "env-npu", "npu"))
        return cls(eps)

    def pick(self, preference: str = "auto", min_context: int = 0) -> Endpoint:
        if preference not in ("auto",) + ROUTES:
            raise ValueError(f"preference must be 'auto' or one of {ROUTES}, got {preference!r}")
        reasons = {}
        candidates = [e for e in self.endpoints if preference == "auto" or e.route == preference]
        if not candidates:
            reasons[preference] = (
                f"no endpoint configured for route {preference!r}"
                + (" (set STRIX_NPU_BASE_URL; FastFlowLM ports are dynamic)" if preference == "npu" else "")
            )
            raise RouteError(reasons)
        qualified = []
        for ep in candidates:
            h = health(ep)
            if not h.available:
                reasons[ep.name] = f"unhealthy: {h.reason}"
                continue
            ctx = context_window(ep) or 0
            if ctx < min_context:
                reasons[ep.name] = f"context window {ctx} < required {min_context}"
                continue
            qualified.append((ep, ctx))
        if not qualified:
            raise RouteError(reasons)
        if preference != "auto":
            return qualified[0][0]
        # auto: largest probed context window wins; NPU preferred on ties -
        # the NPU serves the same tokens at a fraction of the iGPU's watts on
        # Strix Halo, so equal capability routes to the lower-power silicon.
        qualified.sort(key=lambda t: (t[1], t[0].route == "npu"), reverse=True)
        return qualified[0][0]
