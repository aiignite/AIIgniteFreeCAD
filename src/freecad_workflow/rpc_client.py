"""Lightweight XML-RPC client for probing FreeCADMCP (default 127.0.0.1:9875)."""

from __future__ import annotations

import socket
import xmlrpc.client
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RPCStatus:
    """Connectivity status for the local FreeCAD MCP XML-RPC server."""

    host: str
    port: int
    reachable: bool
    detail: str


class FreeCADRPCClient:
    """Minimal XML-RPC bridge matching neka-nat/freecad-mcp addon defaults."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9875, timeout: float = 3.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.url = f"http://{host}:{port}"

    def probe(self) -> RPCStatus:
        """Check whether FreeCAD's MCP XML-RPC listener is accepting connections."""
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                pass
        except OSError as exc:
            return RPCStatus(
                host=self.host,
                port=self.port,
                reachable=False,
                detail=f"Port {self.port} unreachable ({exc}). Open FreeCAD -> MCP Addon -> Start RPC Server.",
            )

        try:
            proxy = self._proxy()
            result = proxy.ping()
            return RPCStatus(
                host=self.host,
                port=self.port,
                reachable=True,
                detail=f"Connected to FreeCADMCP XML-RPC (ping={result!r})",
            )
        except Exception as exc:  # noqa: BLE001
            return RPCStatus(
                host=self.host,
                port=self.port,
                reachable=True,
                detail=f"Port {self.port} is open (ping returned: {exc})",
            )

    def execute_code(self, code: str) -> Any:
        """Execute a Python snippet inside the running FreeCAD session via XML-RPC."""
        return self._proxy().execute_code(code)

    def _proxy(self) -> xmlrpc.client.ServerProxy:
        transport = _TimeoutTransport(timeout=self.timeout)
        return xmlrpc.client.ServerProxy(self.url, transport=transport, allow_none=True)


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host: Any) -> Any:
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn
