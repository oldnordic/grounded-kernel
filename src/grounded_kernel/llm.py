"""Minimal OpenAI-compatible chat-completions client.

Standard library only. Configuration ONLY from environment variables.
"""

import json
import os
import urllib.request
import urllib.error

class LLMError(Exception):
    """Honest error payloads."""
    pass

def complete(messages, max_tokens=None, temperature=None):
    base_url = os.environ.get("GKH_LLM_BASE_URL")
    api_key = os.environ.get("GKH_LLM_API_KEY")
    model = os.environ.get("GKH_LLM_MODEL")
    timeout = int(os.environ.get("GKH_LLM_TIMEOUT", "300"))
    if max_tokens is None:
        max_tokens = int(os.environ.get("GKH_LLM_MAX_TOKENS", "2048"))
    if temperature is None:
        try:
            temperature = float(os.environ.get("GKH_LLM_TEMPERATURE", "0.0"))
        except (ValueError, TypeError):
            temperature = 0.0
    
    if not base_url or not api_key or not model:
        return None, {"error": "Missing required LLM environment variables (GKH_LLM_BASE_URL, GKH_LLM_API_KEY, GKH_LLM_MODEL)"}, None

    req_url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    use_stream = os.environ.get("GKH_LLM_STREAM", "1") not in ("0", "false", "False", "no", "NO")

    if not use_stream:
        data = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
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
                    return content, None, usage
                except (json.JSONDecodeError, KeyError, IndexError) as e:
                    return None, {"error": "Malformed JSON response from LLM endpoint", "details": str(e), "body_snippet": body[:200]}, None
        except urllib.error.HTTPError as e:
            return None, {"error": "HTTP error from LLM endpoint", "code": e.code, "reason": e.reason}, None
        except urllib.error.URLError as e:
            return None, {"error": "Unreachable LLM endpoint", "reason": str(e.reason)}, None
        except Exception as e:
            return None, {"error": "Unexpected error communicating with LLM", "type": type(e).__name__}, None

    # Streaming path
    data = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    req = urllib.request.Request(req_url, headers=headers, data=json.dumps(data).encode("utf-8"))
    accumulated_content = []
    accumulated_reasoning = []
    usage = None
    done_received = False
    stream_interrupted = False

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
                    return content, None, usage
                except (json.JSONDecodeError, KeyError, IndexError) as e:
                    return None, {"error": "Malformed JSON response from LLM endpoint", "details": str(e), "body_snippet": body[:200]}, None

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
                    delta = choice.get("delta") or {}
                    c = delta.get("content")
                    if c:
                        accumulated_content.append(c)
                    r = delta.get("reasoning_content")
                    if r:
                        accumulated_reasoning.append(r)
    except urllib.error.HTTPError as e:
        if not accumulated_content and not accumulated_reasoning:
            return None, {"error": "HTTP error from LLM endpoint", "code": e.code, "reason": e.reason}, None
        stream_interrupted = True
    except urllib.error.URLError as e:
        if not accumulated_content and not accumulated_reasoning:
            return None, {"error": "Unreachable LLM endpoint", "reason": str(e.reason)}, None
        stream_interrupted = True
    except Exception as e:
        if not accumulated_content and not accumulated_reasoning:
            return None, {"error": "Unexpected error communicating with LLM", "type": type(e).__name__, "details": str(e)}, None
        stream_interrupted = True

    if not done_received:
        stream_interrupted = True

    if not accumulated_content and not accumulated_reasoning:
        if not done_received:
            return None, {"error": "LLM stream disconnected before any content was received"}, None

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

    return content, None, usage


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

    for segment_idx in range(max_segments):
        content, err, usage = complete(
            current_messages, max_tokens=segment_tokens, temperature=temperature
        )
        if err is not None:
            if not assembled_segments:
                details = {
                    "segments": [],
                    "interventions": [],
                    "stats": {"segments": 0, "interventions": 0},
                }
                return None, err, None, details
            break

        if content is None:
            break

        last_usage = usage
        segments.append(content)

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
    }

    return full_content, None, last_usage, details

