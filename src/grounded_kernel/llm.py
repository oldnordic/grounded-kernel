"""Minimal OpenAI-compatible chat-completions client.

Standard library only. Configuration from environment variables with per-phase
overrides (e.g. GKH_LLM_MUTATOR_*, GKH_LLM_REVIEWER_*) falling back to global
GKH_LLM_* vars, or explicit function parameters.
"""

import json
import os
import time
import urllib.request
import urllib.error
from typing import Any, Dict, List, Optional, Tuple, Union


def _http_error_body(exc: urllib.error.HTTPError, limit: int = 500) -> str:
    """Best-effort snippet of an HTTP error response body (servers put the real reason there)."""
    try:
        return exc.read().decode("utf-8", errors="replace")[:limit]
    except Exception:
        return ""


class LLMError(Exception):
    """Honest error payloads."""
    pass


class LLMResult(tuple):
    """3-tuple (content, err, usage) that preserves backward compatibility with
    tuple unpacking while exposing .tool_calls, .finish_reason, .latency_seconds, and .tokens_per_second.
    """
    def __new__(
        cls,
        content: Optional[str],
        err: Optional[dict],
        usage: Optional[dict],
        tool_calls: Optional[list] = None,
        finish_reason: Optional[str] = None,
        latency_seconds: float = 0.0,
        tokens_per_second: float = 0.0,
    ):
        instance = super().__new__(cls, (content, err, usage))
        instance.content = content
        instance.err = err
        instance.usage = usage
        instance.tool_calls = tool_calls
        instance.finish_reason = finish_reason
        instance.latency_seconds = latency_seconds
        instance.tokens_per_second = tokens_per_second
        return instance


_TOOL_CALLING_PROBE_CACHE: Dict[str, bool] = {}
_SERVER_CTX_CACHE: Dict[str, Optional[int]] = {}


def _wants_thinking_disabled(reasoning_effort: Optional[str]) -> bool:
    """Maps reasoning_effort "off"/"none" to llama.cpp's hard no-think knob.

    Live probe 2026-09-02 (llama.cpp server, Qwen3.6-35B-A3B):
    reasoning_effort="low" is accepted but does NOT stop reasoning spirals on
    hard prompts, while chat_template_kwargs.enable_thinking=false stops
    reasoning entirely (3 completion tokens vs 6+ on a trivial prompt). Both
    fields are sent together; servers that don't know chat_template_kwargs
    ignore it. low/medium/high behavior is unchanged.
    """
    return (reasoning_effort or "").strip().lower() in ("off", "none")


def is_local_endpoint(base_url: Optional[str] = None) -> bool:
    """Detects whether the configured LLM endpoint is running on local hardware or a LAN node."""
    url = (base_url or os.environ.get("GKH_LLM_BASE_URL", "")).strip().lower()
    if not url:
        return True  # Default to local
    return any(host in url for host in (
        "localhost", "127.0.0.1", "0.0.0.0", "strix",
        "192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.20.",
        "172.21.", "172.22.", "172.23.", "172.24.", "172.25.", "172.26.", "172.27.",
        "172.28.", "172.29.", "172.30.", "172.31.",
        ":8080", ":11434", ":8000", ":9876",
    ))


def resolve_llm_config(
    phase: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Resolves (base_url, api_key, model) honoring per-call overrides, then per-phase env vars,
    falling back to global GKH_LLM_* env vars.

    Resolution order per parameter:
    1. Explicit function argument (if non-None)
    2. Phase-scoped env var: GKH_LLM_<PHASE>_<PARAM> (e.g. GKH_LLM_MUTATOR_BASE_URL)
    3. Global env var: GKH_LLM_<PARAM> (e.g. GKH_LLM_BASE_URL)
    """
    phase_prefix = f"GKH_LLM_{phase.upper()}_" if phase else None

    if base_url is None:
        if phase_prefix and phase_prefix + "BASE_URL" in os.environ:
            base_url = os.environ[phase_prefix + "BASE_URL"]
        else:
            base_url = os.environ.get("GKH_LLM_BASE_URL")

    if api_key is None:
        if phase_prefix and phase_prefix + "API_KEY" in os.environ:
            api_key = os.environ[phase_prefix + "API_KEY"]
        else:
            api_key = os.environ.get("GKH_LLM_API_KEY")

    if model is None:
        if phase_prefix and phase_prefix + "MODEL" in os.environ:
            model = os.environ[phase_prefix + "MODEL"]
        else:
            model = os.environ.get("GKH_LLM_MODEL")

    return base_url, api_key, model


def probe_server_props(base_url: str, timeout: int = 5) -> Optional[dict]:
    """GET the server's /props document, or None when unreachable/absent.

    F5 (live evidence 2026-09-02): GKH_LLM_BASE_URL conventionally ends in
    /v1, and llama.cpp serves /props at the server ROOT - probing /v1/props
    404s and the probe silently fell back to 32768 against a server launched
    with -c 131072. Probe the root-level /props first when the base URL
    carries an API-version suffix, keeping the suffixed path as fallback for
    servers that do mount it there.
    """
    base_url = base_url.rstrip("/")
    probe_urls = []
    for suffix in ("/v1beta", "/v1"):
        if base_url.lower().endswith(suffix):
            probe_urls.append(f"{base_url[: -len(suffix)]}/props")
            break
    probe_urls.append(f"{base_url}/props")

    for req_url in probe_urls:
        try:
            req = urllib.request.Request(req_url, headers={"User-Agent": "grounded-kernel/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            pass
    return None


def probe_server_context_window(
    base_url: Optional[str] = None,
    timeout: int = 5,
) -> Optional[int]:
    """Probes the server context window size (n_ctx) to manage context limits proactively."""
    if "GKH_SERVER_N_CTX" in os.environ:
        try:
            return int(os.environ["GKH_SERVER_N_CTX"])
        except ValueError:
            pass

    base_url = (base_url or os.environ.get("GKH_LLM_BASE_URL", "")).rstrip("/")
    if not base_url:
        return None

    if base_url in _SERVER_CTX_CACHE:
        return _SERVER_CTX_CACHE[base_url]

    data = probe_server_props(base_url, timeout=timeout)
    if data:
        n_ctx = data.get("default_generation_settings", {}).get("n_ctx") or data.get("n_ctx")
        if n_ctx and isinstance(n_ctx, int):
            _SERVER_CTX_CACHE[base_url] = n_ctx
            return n_ctx

    # Default fallback for local servers: 32768
    if is_local_endpoint(base_url):
        _SERVER_CTX_CACHE[base_url] = 32768
        return 32768

    _SERVER_CTX_CACHE[base_url] = None
    return None


def probe_tool_calling_capability(
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 10,
) -> bool:
    """Probes the configured endpoint once to check if native tool calling is supported."""
    env_setting = os.environ.get("GKH_TOOL_CALLING", "auto").strip().lower()
    if env_setting in ("0", "false", "no", "off"):
        return False
    if env_setting in ("1", "true", "yes", "on"):
        return True

    base_url = base_url or os.environ.get("GKH_LLM_BASE_URL")
    api_key = api_key or os.environ.get("GKH_LLM_API_KEY", "none")
    model = model or os.environ.get("GKH_LLM_MODEL", "")

    if not base_url or not model:
        return False

    cache_key = f"{base_url.rstrip('/')}::{model}"
    if cache_key in _TOOL_CALLING_PROBE_CACHE:
        return _TOOL_CALLING_PROBE_CACHE[cache_key]

    req_url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    probe_payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "tools": [{
            "type": "function",
            "function": {
                "name": "probe",
                "description": "capability probe",
                "parameters": {"type": "object", "properties": {}}
            }
        }],
        "tool_choice": "auto",
        "stream": False,
    }
    try:
        req = urllib.request.Request(req_url, headers=headers, data=json.dumps(probe_payload).encode("utf-8"))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            verdict = (resp.status == 200)
            _TOOL_CALLING_PROBE_CACHE[cache_key] = verdict
            return verdict
    except urllib.error.HTTPError:
        _TOOL_CALLING_PROBE_CACHE[cache_key] = False
        return False
    except Exception:
        _TOOL_CALLING_PROBE_CACHE[cache_key] = False
        return False


def complete(
    messages,
    max_tokens=None,
    temperature=None,
    tools: Optional[list] = None,
    tool_choice: Optional[Union[str, dict]] = None,
    reasoning_effort: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    phase: Optional[str] = None,
):
    """Executes chat completion request against an OpenAI-compatible endpoint.

    Configuration resolution:
    - Explicit `base_url`, `api_key`, `model` arguments win if passed.
    - If `phase` is specified (e.g. 'MUTATOR', 'REVIEWER'), reads `GKH_LLM_<PHASE>_*`
      env vars (e.g. `GKH_LLM_MUTATOR_BASE_URL`, `GKH_LLM_REVIEWER_MODEL`).
    - Falls back to global `GKH_LLM_BASE_URL`, `GKH_LLM_API_KEY`, `GKH_LLM_MODEL`.
    """
    base_url, api_key, model = resolve_llm_config(
        phase=phase,
        base_url=base_url,
        api_key=api_key,
        model=model,
    )
    if not base_url or not api_key or not model:
        return LLMResult(None, {"error": "Missing required LLM environment variables (GKH_LLM_BASE_URL, GKH_LLM_API_KEY, GKH_LLM_MODEL)"}, None)

    timeout = int(os.environ.get("GKH_LLM_TIMEOUT", "300"))
    if max_tokens is None:
        max_tokens = int(os.environ.get("GKH_LLM_MAX_TOKENS", "2048"))
    if temperature is None:
        phase_prefix = f"GKH_LLM_{phase.upper()}_" if phase else None
        temp_str = None
        if phase_prefix and phase_prefix + "TEMPERATURE" in os.environ:
            temp_str = os.environ[phase_prefix + "TEMPERATURE"]
        elif "GKH_LLM_TEMPERATURE" in os.environ:
            temp_str = os.environ["GKH_LLM_TEMPERATURE"]
        if temp_str is not None:
            try:
                temperature = float(temp_str)
            except (ValueError, TypeError):
                temperature = 0.0

    # Endpoint-specific adaptations:
    # Kimi coding endpoint (https://api.kimi.com/coding/v1 or model k3) strictly requires temperature=1:
    # {"error":{"message":"invalid temperature: only 1 is allowed for this model","type":"invalid_request_error"}}
    is_kimi_coding = (
        "kimi.com/coding" in (base_url or "").lower()
        or (model or "").strip().lower() in ("k3", "kimi-for-coding/k3")
    )
    if is_kimi_coding:
        if temperature is None or temperature != 1.0:
            temperature = 1.0
    elif temperature is None:
        temperature = 0.0

    req_url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    use_stream = os.environ.get("GKH_LLM_STREAM", "1") not in ("0", "false", "False", "no", "NO")
    if reasoning_effort is None:
        reasoning_effort = os.environ.get("GKH_LLM_REASONING_EFFORT")

    t_start = time.time()

    if not use_stream:
        data = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if reasoning_effort is not None:
            data["reasoning_effort"] = reasoning_effort
        if _wants_thinking_disabled(reasoning_effort):
            data["chat_template_kwargs"] = {"enable_thinking": False}
        if tools:
            data["tools"] = tools
            data["tool_choice"] = tool_choice if tool_choice is not None else "auto"

        req = urllib.request.Request(req_url, headers=headers, data=json.dumps(data).encode("utf-8"))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                body = response.read().decode("utf-8")
                try:
                    resp_data = json.loads(body)
                    msg = resp_data["choices"][0]["message"]
                    raw_content = msg.get("content") or ""
                    reasoning = msg.get("reasoning_content") or ""
                    if reasoning and not raw_content:
                        content = f"<thought>\n{reasoning}\n</thought>"
                    elif reasoning and raw_content:
                        content = f"<thought>\n{reasoning}\n</thought>\n{raw_content}"
                    else:
                        content = raw_content
                    usage = resp_data.get("usage")
                    tool_calls = msg.get("tool_calls")
                    finish_reason = (resp_data.get("choices") or [{}])[0].get("finish_reason")
                    lat = max(0.001, time.time() - t_start)
                    comp_toks = (usage.get("completion_tokens", 0) if isinstance(usage, dict) else 0)
                    tps = (comp_toks / lat) if comp_toks > 0 else 0.0
                    return LLMResult(content, None, usage, tool_calls=tool_calls, finish_reason=finish_reason, latency_seconds=lat, tokens_per_second=tps)
                except (json.JSONDecodeError, KeyError, IndexError) as e:
                    return LLMResult(None, {"error": "Malformed JSON response from LLM endpoint", "details": str(e), "body_snippet": body[:200]}, None)
        except urllib.error.HTTPError as e:
            return LLMResult(None, {"error": "HTTP error from LLM endpoint", "code": e.code, "reason": e.reason, "body_snippet": _http_error_body(e)}, None)
        except urllib.error.URLError as e:
            return LLMResult(None, {"error": "Unreachable LLM endpoint", "reason": str(e.reason)}, None)
        except Exception as e:
            return LLMResult(None, {"error": "Unexpected error communicating with LLM", "type": type(e).__name__}, None)

    # Streaming path
    data = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if reasoning_effort is not None:
        data["reasoning_effort"] = reasoning_effort
    if _wants_thinking_disabled(reasoning_effort):
        data["chat_template_kwargs"] = {"enable_thinking": False}
    if tools:
        data["tools"] = tools
        data["tool_choice"] = tool_choice if tool_choice is not None else "auto"

    req = urllib.request.Request(req_url, headers=headers, data=json.dumps(data).encode("utf-8"))
    accumulated_content = []
    accumulated_reasoning = []
    accumulated_tool_calls: Dict[int, dict] = {}
    usage = None
    done_received = False
    stream_interrupted = False
    stream_finish_reason = None

    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("text/event-stream"):
                body = response.read().decode("utf-8")
                try:
                    resp_data = json.loads(body)
                    msg = resp_data["choices"][0]["message"]
                    raw_content = msg.get("content") or ""
                    reasoning = msg.get("reasoning_content") or ""
                    if reasoning and not raw_content:
                        content = f"<thought>\n{reasoning}\n</thought>"
                    elif reasoning and raw_content:
                        content = f"<thought>\n{reasoning}\n</thought>\n{raw_content}"
                    else:
                        content = raw_content
                    usage = resp_data.get("usage")
                    tool_calls = msg.get("tool_calls")
                    finish_reason = (resp_data.get("choices") or [{}])[0].get("finish_reason")
                    return LLMResult(content, None, usage, tool_calls=tool_calls, finish_reason=finish_reason)
                except (json.JSONDecodeError, KeyError, IndexError) as e:
                    return LLMResult(None, {"error": "Malformed JSON response from LLM endpoint", "details": str(e), "body_snippet": body[:200]}, None)

            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if line == "data: [DONE]" or line.startswith("data: [DONE]"):
                    done_received = True
                    break
                if line.startswith("data:"):
                    payload = line[5:].strip()
                else:
                    continue
                if not payload:
                    continue
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                if chunk.get("usage"):
                    usage = chunk["usage"]

                choices = chunk.get("choices") or []
                for choice in choices:
                    if choice.get("finish_reason"):
                        stream_finish_reason = choice["finish_reason"]
                    delta = choice.get("delta") or {}
                    c = delta.get("content")
                    if c:
                        accumulated_content.append(c)
                    r = delta.get("reasoning_content")
                    if r:
                        accumulated_reasoning.append(r)
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        if idx not in accumulated_tool_calls:
                            accumulated_tool_calls[idx] = {
                                "id": tc.get("id") or f"call_{idx}",
                                "type": tc.get("type") or "function",
                                "function": {
                                    "name": tc.get("function", {}).get("name", "") or "",
                                    "arguments": tc.get("function", {}).get("arguments", "") or "",
                                }
                            }
                        else:
                            entry = accumulated_tool_calls[idx]
                            if tc.get("id"):
                                entry["id"] = tc["id"]
                            f_delta = tc.get("function") or {}
                            if f_delta.get("name"):
                                entry["function"]["name"] += f_delta["name"]
                            if f_delta.get("arguments"):
                                entry["function"]["arguments"] += f_delta["arguments"]
    except urllib.error.HTTPError as e:
        if not accumulated_content and not accumulated_reasoning and not accumulated_tool_calls:
            return LLMResult(None, {"error": "HTTP error from LLM endpoint", "code": e.code, "reason": e.reason, "body_snippet": _http_error_body(e)}, None)
        stream_interrupted = True
    except urllib.error.URLError as e:
        if not accumulated_content and not accumulated_reasoning and not accumulated_tool_calls:
            return LLMResult(None, {"error": "Unreachable LLM endpoint", "reason": str(e.reason)}, None)
        stream_interrupted = True
    except Exception as e:
        if not accumulated_content and not accumulated_reasoning and not accumulated_tool_calls:
            return LLMResult(None, {"error": "Unexpected error communicating with LLM", "type": type(e).__name__, "details": str(e)}, None)
        stream_interrupted = True

    if not done_received:
        stream_interrupted = True

    if not accumulated_content and not accumulated_reasoning and not accumulated_tool_calls:
        if not done_received:
            return LLMResult(None, {"error": "LLM stream disconnected before any content was received"}, None)

    raw_content = "".join(accumulated_content)
    reasoning = "".join(accumulated_reasoning)
    if reasoning and not raw_content:
        content = f"<thought>\n{reasoning}\n</thought>"
    elif reasoning and raw_content:
        content = f"<thought>\n{reasoning}\n</thought>\n{raw_content}"
    else:
        content = raw_content

    if stream_interrupted:
        if usage is None:
            usage = {"stream_interrupted": True}
        elif isinstance(usage, dict):
            usage = dict(usage)
            usage["stream_interrupted"] = True

    final_tool_calls = [accumulated_tool_calls[i] for i in sorted(accumulated_tool_calls.keys())] if accumulated_tool_calls else None
    lat = max(0.001, time.time() - t_start)
    comp_toks = (usage.get("completion_tokens", 0) if isinstance(usage, dict) else 0)
    tps = (comp_toks / lat) if comp_toks > 0 else 0.0
    return LLMResult(content, None, usage, tool_calls=final_tool_calls, finish_reason=stream_finish_reason, latency_seconds=lat, tokens_per_second=tps)



def guided_complete(
    messages,
    task=None,
    max_segments=8,
    segment_tokens=256,
    temperature=None,
    kernel=None,
    session_id="default_session",
    task_id=None,
    read_paths_prior=None,
    has_compaction=False,
    tools: Optional[list] = None,
    tool_choice: Optional[Union[str, dict]] = None,
    reasoning_effort: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    phase: Optional[str] = None,
):
    """Rule-guided chain-of-thought completion channel (GCOT).

    Segments generation into chunks of ~256 tokens, running deterministic
    pattern detectors at segment boundaries. When banned reasoning is detected,
    an intervention notice is injected and generation continues with the
    correction visible. All segment calls are traced, and interventions are
    ledgered.
    """
    from .detectors import run_detectors

    if temperature is None:
        try:
            temperature = float(os.environ.get("GKH_LLM_TEMPERATURE", "0.0"))
        except (ValueError, TypeError):
            temperature = 0.0

    current_messages = [dict(m) for m in messages]
    assembled_segments = []
    segments = []
    interventions = []
    last_usage = None
    captured_tool_calls = None

    for segment_idx in range(max_segments):
        res = complete(
            current_messages,
            max_tokens=segment_tokens,
            temperature=temperature,
            tools=tools,
            tool_choice=tool_choice,
            reasoning_effort=reasoning_effort,
            base_url=base_url,
            api_key=api_key,
            model=model,
            phase=phase,
        )
        content, err, usage = res[0], res[1], res[2]
        if getattr(res, "tool_calls", None):
            captured_tool_calls = res.tool_calls

        if err is not None:
            if not assembled_segments:
                details = {
                    "segments": [],
                    "interventions": [],
                    "stats": {"segments": 0, "interventions": 0},
                    "tool_calls": None,
                }
                return None, err, None, details
            break

        if content is None and not captured_tool_calls:
            break

        last_usage = usage
        if content:
            segments.append(content)

        # If tool calls were returned, break segment loop early to execute tools
        if captured_tool_calls:
            assembled_segments.append(content or "")
            break

        # Trace capture per segment
        if kernel is not None and hasattr(kernel, "_capture_llm_trace"):
            kernel._capture_llm_trace(
                current_messages,
                content,
                usage,
                task_label=task or "guided_complete",
                session_id=session_id,
            )

        finding = run_detectors(content, read_paths_prior=read_paths_prior, has_compaction=has_compaction)
        if finding is not None:
            rule_id = finding["rule_id"]
            matched_text = finding["matched_text"]
            guidance = finding.get("guidance", f"{matched_text} — correct course and proceed with code edits or verification.")
            intervention_msg = f"[HARNESS RULE {rule_id}]: {guidance}"

            intervention_entry = {
                "rule_id": rule_id,
                "matched_text": matched_text,
                "segment_index": segment_idx,
            }
            interventions.append(intervention_entry)

            # Emit GCOTInterventionEvent on event bus
            if kernel is not None and hasattr(kernel, "event_bus") and kernel.event_bus is not None:
                try:
                    from .events import GCOTInterventionEvent
                    kernel.event_bus.emit(
                        GCOTInterventionEvent(
                            detector_name=rule_id,
                            turn=segment_idx,
                            matched_pattern=matched_text,
                            steer_text=guidance,
                            campaign_id=session_id,
                            generation=None,
                            outcome="pending",
                        )
                    )
                except Exception:
                    pass

            # Interventions get their own ledger entries
            if kernel is not None and hasattr(kernel, "ledger_append"):
                try:
                    payload = dict(intervention_entry)
                    if task_id is not None:
                        payload["task_id"] = task_id
                    kernel.ledger_append(
                        session_id=session_id,
                        kind="gcot_intervention",
                        verdict=None,
                        payload=payload,
                        receipts=[],
                        budget=0,
                    )
                except Exception:
                    pass

            assembled_segments.append(content)
            assembled_segments.append(intervention_msg)

            # Continue generation with the correction visible
            current_messages.append({"role": "assistant", "content": content})
            current_messages.append({"role": "user", "content": intervention_msg})
        else:
            assembled_segments.append(content)
            # Clean segment: completion finished
            break

    if len(assembled_segments) > 1:
        full_content = "\n\n".join(assembled_segments)
    elif assembled_segments:
        full_content = assembled_segments[0]
    else:
        full_content = ""

    details = {
        "segments": segments,
        "interventions": interventions,
        "stats": {
            "segments": len(segments),
            "interventions": len(interventions),
        },
        "tool_calls": captured_tool_calls,
    }

    return full_content, None, last_usage, details

