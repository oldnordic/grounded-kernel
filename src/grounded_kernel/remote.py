"""Remote Kernel Client Proxy for Distributed GKH Execution."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Optional

from .errors import KernelError
from .receipts import CommandReceipt
from .responses import Provenance, Response, make_response


class RemoteKernelProxy:
    """Transparent client proxy for a remote GKH daemon."""

    def __init__(
        self,
        endpoint: str,
        auth_token: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.auth_token = auth_token
        self.timeout = timeout

    def _rpc_call(self, method: str, params: dict[str, Any]) -> Response:
        url = f"{self.endpoint}/v1/rpc"
        req_id = str(uuid.uuid4())
        payload = json.dumps({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": req_id,
        }).encode("utf-8")

        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"

        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")

        # Dynamically scale HTTP socket timeout if the specific RPC call has a longer execution timeout
        req_timeout = max(self.timeout, (params.get("timeout") or 0) + 15)
        try:
            with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise PermissionError("Remote daemon rejected authentication token.")
            err_body = e.read().decode("utf-8") if e.fp else str(e)
            raise KernelError(f"Remote daemon error (HTTP {e.code}): {err_body}")
        except Exception as ex:
            raise KernelError(f"Failed to connect to remote GKH daemon at {self.endpoint}: {ex}")

        if "error" in data:
            raise KernelError(f"Remote Kernel execution error: {data['error'].get('message', 'Unknown error')}")

        result_dict = data.get("result", {})
        payload = result_dict.get("payload", {})
        budget = result_dict.get("budget", 400)
        truncated = result_dict.get("truncated", False)

        raw_prov = result_dict.get("provenance", {})
        raw_receipts = raw_prov.get("commands", [])
        command_receipts = []
        for r in raw_receipts:
            if isinstance(r, dict):
                command_receipts.append(CommandReceipt(
                    argv=tuple(r.get("argv", [])),
                    cwd=r.get("cwd", ""),
                    returncode=r.get("returncode", 0),
                    stdout=r.get("stdout", ""),
                    stderr=r.get("stderr", ""),
                    started_at=r.get("started_at", "") or r.get("timestamp", ""),
                    duration_ms=r.get("duration_ms", 0),
                    timed_out=r.get("timed_out", False),
                    stdin=r.get("stdin", ""),
                ))
            elif isinstance(r, CommandReceipt):
                command_receipts.append(r)

        from datetime import datetime, timezone
        ts = raw_prov.get("timestamp") or datetime.now(timezone.utc).isoformat()
        dbs = raw_prov.get("dbs", {})
        git_head = raw_prov.get("git_head")
        provenance = Provenance(commands=command_receipts, timestamp=ts, dbs=dbs, git_head=git_head)
        token_estimate = len(json.dumps(payload)) // 4
        return Response(
            verb=method,
            payload=payload,
            provenance=provenance,
            token_estimate=token_estimate,
            budget=budget,
            truncated=truncated,
        )

    def read(self, path: str, start: int = 1, end: int = 100, **kwargs: Any) -> Response:
        params = {"path": path, "start": start, "end": end, **kwargs}
        return self._rpc_call("read", params)

    def write(self, path: str, content: str, **kwargs: Any) -> Response:
        params = {"path": path, "content": content, **kwargs}
        return self._rpc_call("write", params)

    def edit(self, path: str, search: str, replace: str, **kwargs: Any) -> Response:
        params = {"path": path, "search": search, "replace": replace, **kwargs}
        return self._rpc_call("edit", params)

    def patch(self, path: str, target: str, replacement: str, budget: int = 400, **kwargs: Any) -> Response:
        params = {
            "path": path,
            "target": target,
            "replacement": replacement,
            "budget": budget,
            **kwargs,
        }
        return self._rpc_call("patch", params)

    def exec(self, cmd: str, budget: int = 1200, **kwargs: Any) -> Response:
        params = {"cmd": cmd, "budget": budget, **kwargs}
        return self._rpc_call("exec", params)

    def verify(self, scope: str = "narrow", **kwargs: Any) -> Response:
        params = {"scope": scope, **kwargs}
        return self._rpc_call("verify", params)

    def search(self, pattern: str, **kwargs: Any) -> Response:
        params = {"pattern": pattern, **kwargs}
        return self._rpc_call("search", params)

    def investigate(self, symbol: str, path: str | None = None, **kwargs: Any) -> Response:
        params = {"symbol": symbol, "path": path, **kwargs}
        return self._rpc_call("investigate", params)

    def ping(self, timeout: float = 5.0) -> dict:
        """Measure round-trip network ping latency and retrieve remote host load telemetry."""
        url = f"{self.endpoint}/ping"
        req = urllib.request.Request(url, headers={"User-Agent": "grounded-kernel/1.0"})
        if self.auth_token:
            req.add_header("Authorization", f"Bearer {self.auth_token}")
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as ex:
            return {"status": "error", "error": str(ex), "rtt_ms": -1.0}
        t1 = time.perf_counter()
        data["rtt_ms"] = round((t1 - t0) * 1000.0, 2)
        return data

    def __getattr__(self, name: str) -> Any:
        """Dynamic forwarding for any other Kernel verb."""
        def _dynamic_verb(**kwargs: Any) -> Response:
            return self._rpc_call(name, kwargs)
        return _dynamic_verb
