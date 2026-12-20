# SPDX-License-Identifier: Apache-2.0
"""A stdio MCP client session to the MATLAB MCP server, callable from synchronous code."""
from __future__ import annotations

import asyncio
import os
import shlex
import threading
from typing import Any

from niyamic_ai.secrets import redact

COMMAND_ENV = "NIYAMIC_AI_MATLAB_MCP"


class MatlabMCPError(RuntimeError):
    """The MATLAB MCP server could not be started or a call failed."""


def _text(result: Any) -> str:
    return "\n".join(getattr(c, "text", "") for c in result.content or [] if hasattr(c, "text"))


class MatlabMCPClient:
    """A stdio MCP session on a background event loop, callable from synchronous code."""

    def __init__(self, command: list[str], *, env: dict[str, str] | None = None,
                 startup_timeout_s: float = 300.0):
        if not command:
            raise MatlabMCPError(f"no MATLAB MCP server command: set server_command in the run "
                                 f"config or the {COMMAND_ENV} environment variable")
        self.command = command
        self.env = env or {}
        self.startup_timeout_s = startup_timeout_s
        self.tools: dict[str, dict[str, Any]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client: Any = None
        self._stop: asyncio.Event | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> MatlabMCPClient:
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()),
                                        name="niyamic-ai-matlab-mcp", daemon=True)
        self._thread.start()
        if not self._ready.wait(self.startup_timeout_s):
            self.close()
            raise MatlabMCPError(f"the MATLAB MCP server did not start within "
                                 f"{self.startup_timeout_s:.0f} s")
        if self._error is not None:
            raise MatlabMCPError(redact(f"could not start the MATLAB MCP server: "
                                        f"{type(self._error).__name__}: {self._error}"))
        return self

    async def _main(self) -> None:
        from mcp.client.client import Client
        from mcp.client.stdio import StdioServerParameters

        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        params = StdioServerParameters(command=self.command[0], args=self.command[1:],
                                       env=self.env)
        try:
            async with Client(params) as client:
                self._client = client
                listed = await client.list_tools()
                self.tools = {t.name: dict(t.input_schema or {}) for t in listed.tools}
                self._ready.set()
                await self._stop.wait()
        except BaseException as exc:  # reported by start() or the next call
            self._error = exc
        finally:
            self._client = None
            self._ready.set()

    def call(self, tool: str, arguments: dict[str, Any], timeout_s: float) -> tuple[bool, str]:
        """Call ``tool``; return ``(ok, text)``."""
        if self._client is None or self._loop is None:
            raise MatlabMCPError("the MATLAB MCP session is closed"
                                 + (f": {redact(str(self._error))}" if self._error else ""))
        future = asyncio.run_coroutine_threadsafe(self._client.call_tool(tool, arguments),
                                                  self._loop)
        try:
            result = future.result(timeout_s)
        except TimeoutError as exc:
            future.cancel()
            raise MatlabMCPError(f"{tool} did not finish within {timeout_s:.0f} s") from exc
        return not result.is_error, _text(result)

    def close(self) -> None:
        if self._loop is not None and self._stop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread is not None:
            self._thread.join(30)


def server_command(value: str | list[str] | None) -> list[str]:
    if value is None:
        value = os.environ.get(COMMAND_ENV, "")
    if isinstance(value, str):
        return shlex.split(value)
    return [str(v) for v in value]
