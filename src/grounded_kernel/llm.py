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

def complete(messages, max_tokens=1024, temperature=0.0):
    base_url = os.environ.get("GKH_LLM_BASE_URL")
    api_key = os.environ.get("GKH_LLM_API_KEY")
    model = os.environ.get("GKH_LLM_MODEL")
    timeout = int(os.environ.get("GKH_LLM_TIMEOUT", "120"))
    
    if not base_url or not api_key or not model:
        return None, {"error": "Missing required LLM environment variables (GKH_LLM_BASE_URL, GKH_LLM_API_KEY, GKH_LLM_MODEL)"}, None

    req_url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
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
                content = resp_data["choices"][0]["message"]["content"]
                usage = resp_data.get("usage")
                return content, None, usage
            except (json.JSONDecodeError, KeyError, IndexError) as e:
                return None, {"error": "Malformed JSON response from LLM endpoint", "details": str(e), "body_snippet": body[:200]}, None
    except urllib.error.HTTPError as e:
        # DO NOT leak API key. We just include code and reason.
        return None, {"error": "HTTP error from LLM endpoint", "code": e.code, "reason": e.reason}, None
    except urllib.error.URLError as e:
        return None, {"error": "Unreachable LLM endpoint", "reason": str(e.reason)}, None
    except Exception as e:
        return None, {"error": "Unexpected error communicating with LLM", "type": type(e).__name__}, None
