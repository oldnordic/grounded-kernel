"""GKH Worker Daemon — Zero-Dependency HTTP/JSON-RPC Server for Distributed Execution."""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from .errors import KernelError
from .hardware_lock import HardwareLock
from .kernel import Kernel
from .worktree_manager import EphemeralWorktreeManager

logger = logging.getLogger("gkh.daemon")


class GKHServerHandler(BaseHTTPRequestHandler):
    """Handles JSON-RPC verb dispatches with Bearer authentication and path sandboxing."""

    server: GKHServer  # Type hint for IDE

    def _send_json(self, status_code: int, data: dict[str, Any]) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _check_auth(self) -> bool:
        if not self.server.auth_token:
            return True
        auth_header = self.headers.get("Authorization", "")
        expected = f"Bearer {self.server.auth_token}"
        return auth_header == expected

    def do_GET(self) -> None:
        if self.path in ("/health", "/ping"):
            import os, time
            load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
            self._send_json(200, {
                "status": "ok",
                "workspace": self.server.workspace,
                "timestamp": time.time(),
                "load_avg": list(load),
            })
        else:
            self._send_json(404, {"error": "Not Found"})

    def do_POST(self) -> None:
        if not self._check_auth():
            self._send_json(401, {"error": "Unauthorized: invalid or missing Bearer token"})
            return

        if self.path not in ("/v1/rpc", "/"):
            self._send_json(404, {"error": "Endpoint not found"})
            return

        try:
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len).decode("utf-8")
            req_data = json.loads(body)
        except Exception as ex:
            self._send_json(400, {"error": f"Invalid JSON payload: {ex}"})
            return

        method = req_data.get("method", "")
        params = req_data.get("params", {})
        req_id = req_data.get("id", None)

        if not hasattr(self.server.kernel, method):
            self._send_json(400, {
                "jsonrpc": "2.0",
                "error": {"code": -32601, "message": f"Method '{method}' not found on Kernel"},
                "id": req_id,
            })
            return

        try:
            # Execute in-process kernel verb
            fn = getattr(self.server.kernel, method)
            res = fn(**params)
            res_dict = res.to_dict() if hasattr(res, "to_dict") else {"result": res}
            self._send_json(200, {
                "jsonrpc": "2.0",
                "result": res_dict,
                "id": req_id,
            })
        except Exception as ex:
            self._send_json(500, {
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": str(ex)},
                "id": req_id,
            })

    def log_message(self, format: str, *args: Any) -> None:
        pass  # Suppress default stdio spam; keep receipts clean


class GKHServer(ThreadingHTTPServer):
    """Zero-dependency HTTP server hosting an in-process Kernel."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 9090,
        workspace: str | None = None,
        auth_token: str | None = None,
    ) -> None:
        from .kernel import connect
        self.workspace = str(Path(workspace or ".").resolve())
        self.auth_token = auth_token
        self.kernel = connect(cwd=self.workspace)
        self.worktree_manager = EphemeralWorktreeManager(repo_root=self.workspace)
        self.worktree_manager.scavenge_stale_worktrees()

        super().__init__((host, port), GKHServerHandler)
        self.server_port = self.socket.getsockname()[1]
