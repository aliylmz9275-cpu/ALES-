"""
mcp_support.py — Model Context Protocol (MCP) Support for ALES

Provides:
1. MCP Client - Connect to external MCP servers (filesystem, git, etc.)
2. MCP Server - Expose ALES tools as MCP server for external clients
3. Tool bridging - Convert between ALES tools and MCP tools
"""
import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import httpx
import websockets

from tool_router import TOOLS, execute_tool

logger = logging.getLogger(__name__)


# ─── CUSTOM EXCEPTIONS ───────────────────────────────────────────────────

class MCPError(RuntimeError):
    """Base exception for MCP errors."""


class MCPConnectionError(MCPError):
    """MCP connection failed."""


class MCPToolError(MCPError):
    """MCP tool execution failed."""


class MCPProtocolError(MCPError):
    """MCP protocol error."""


# ─── MCP TYPES ───────────────────────────────────────────────────────────

@dataclass
class MCPTool:
    """MCP tool representation."""
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class MCPServerConfig:
    """Configuration for an MCP server connection."""
    name: str
    transport: str  # "stdio", "http", "websocket"
    command: list[str] | None = None  # For stdio
    url: str | None = None  # For http/websocket
    env: dict[str, str] = field(default_factory=dict)


# ─── MCP CLIENT ──────────────────────────────────────────────────────────

class MCPClient:
    """Client for connecting to MCP servers and calling their tools."""

    def __init__(self):
        self.servers: dict[str, MCPServerConnection] = {}
        self._tool_cache: dict[str, list[MCPTool]] = {}

    async def connect_stdio(self, name: str, command: list[str], env: dict[str, str] | None = None) -> bool:
        """Connect to MCP server via stdio (subprocess)."""
        conn = StdioConnection(name, command, env or {})
        try:
            await conn.connect()
            self.servers[name] = conn
            self._tool_cache[name] = await conn.list_tools()
            logger.info("Connected to MCP server '%s' via stdio: %d tools", name, len(self._tool_cache[name]))
            return True
        except (TimeoutError, OSError, MCPError) as e:
            logger.error("Failed to connect to MCP server '%s': %s", name, e)
            return False

    async def connect_http(self, name: str, url: str) -> bool:
        """Connect to MCP server via HTTP."""
        conn = HttpConnection(name, url)
        try:
            await conn.connect()
            self.servers[name] = conn
            self._tool_cache[name] = await conn.list_tools()
            logger.info("Connected to MCP server '%s' via HTTP: %d tools", name, len(self._tool_cache[name]))
            return True
        except (TimeoutError, OSError, httpx.HTTPError, MCPError) as e:
            logger.error("Failed to connect to MCP server '%s': %s", name, e)
            return False

    async def connect_websocket(self, name: str, url: str) -> bool:
        """Connect to MCP server via WebSocket."""
        conn = WebSocketConnection(name, url)
        try:
            await conn.connect()
            self.servers[name] = conn
            self._tool_cache[name] = await conn.list_tools()
            logger.info("Connected to MCP server '%s' via WebSocket: %d tools", name, len(self._tool_cache[name]))
            return True
        except (TimeoutError, OSError, websockets.WebSocketException, MCPError) as e:
            logger.error("Failed to connect to MCP server '%s': %s", name, e)
            return False

    async def list_all_tools(self) -> list[MCPTool]:
        """Get all tools from all connected servers."""
        all_tools = []
        for server_name, tools in self._tool_cache.items():
            for tool in tools:
                # Prefix with server name to avoid conflicts
                prefixed = MCPTool(
                    name=f"{server_name}__{tool.name}",
                    description=f"[{server_name}] {tool.description}",
                    input_schema=tool.input_schema,
                )
                all_tools.append(prefixed)
        return all_tools

    async def call_tool(self, tool_name: str, args: dict) -> Any:
        """Call a tool on an MCP server."""
        # Parse server name from tool name (format: server__tool)
        if "__" not in tool_name:
            raise ValueError(f"Invalid MCP tool name format: {tool_name}")
        server_name, actual_tool = tool_name.split("__", 1)

        if server_name not in self.servers:
            raise ValueError(f"MCP server '{server_name}' not connected")

        conn = self.servers[server_name]
        return await conn.call_tool(actual_tool, args)

    async def disconnect_all(self):
        """Disconnect from all servers."""
        for name, conn in self.servers.items():
            try:
                await conn.disconnect()
            except (TimeoutError, OSError, MCPError) as e:
                logger.warning("Error disconnecting from %s: %s", name, e)
        self.servers.clear()
        self._tool_cache.clear()


# ─── MCP SERVER (Expose ALES as MCP Server) ──────────────────────────────

class ALESMCPServer:
    """MCP Server that exposes ALES tools to external clients."""

    def __init__(self, session_id: str | None = None):
        self.session_id = session_id
        self.tools = self._build_mcp_tools()

    def _build_mcp_tools(self) -> list[MCPTool]:
        """Convert ALES tools to MCP format."""
        mcp_tools = []
        for tool in TOOLS:
            fn = tool["function"]
            # Remove session_id from schema (handled internally)
            schema = fn["parameters"].copy()
            if "properties" in schema and "session_id" in schema["properties"]:
                schema["properties"].pop("session_id", None)
                if "required" in schema and "session_id" in schema["required"]:
                    schema["required"].remove("session_id")

            mcp_tools.append(MCPTool(
                name=fn["name"],
                description=fn["description"],
                input_schema=schema,
            ))
        return mcp_tools

    def get_tools_schema(self) -> list[dict]:
        """Get tools in MCP schema format."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.input_schema,
            }
            for t in self.tools
        ]

    async def handle_call(self, tool_name: str, args: dict) -> dict:
        """Handle a tool call from MCP client."""
        # Add session_id if needed
        if self.session_id:
            args["session_id"] = self.session_id

        result = execute_tool(tool_name, args)

        return {
            "content": [
                {
                    "type": "text",
                    "text": result,
                }
            ],
            "isError": result.startswith("[ERROR]"),
        }


# ─── STDIO TRANSPORT (for CLI integration) ──────────────────────────────

async def run_mcp_stdio_server(session_id: str | None = None):
    """Run MCP server over stdio (for use with Claude Desktop, VS Code, etc.)."""
    import sys

    server = ALESMCPServer(session_id)

    # Send initialize response
    init_response = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {},
            },
            "serverInfo": {
                "name": "ales",
                "version": "7.0",
            },
        },
    }
    print(json.dumps(init_response), flush=True)

    # Read requests from stdin
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            request = json.loads(line)
            response = await handle_mcp_request(server, request)
            if response:
                print(json.dumps(response), flush=True)
        except json.JSONDecodeError:
            continue
        except (OSError, ValueError, MCPError) as e:
            logger.error("MCP request error: %s", e)
            error_response = {
                "jsonrpc": "2.0",
                "id": request.get("id") if "request" in locals() else None,
                "error": {"code": -32603, "message": str(e)},
            }
            print(json.dumps(error_response), flush=True)


async def handle_mcp_request(server: ALESMCPServer, request: dict) -> dict | None:
    """Handle an incoming MCP JSON-RPC request."""
    method = request.get("method")
    req_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ales", "version": "7.0"},
            },
        }

    elif method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": server.get_tools_schema()},
        }

    elif method == "tools/call":
        params = request.get("params", {})
        tool_name = params.get("name")
        args = params.get("arguments", {})

        try:
            result = await server.handle_call(tool_name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": result,
            }
        except (OSError, ValueError, MCPError) as e:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(e)},
            }

    elif method == "notifications/initialized":
        # No response needed for notifications
        return None

    else:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


# ─── SINGLETON INSTANCE ──────────────────────────────────────────────────

_mcp_client: MCPClient | None = None


def get_mcp_client() -> MCPClient:
    """Get global MCP client instance."""
    global _mcp_client
    if _mcp_client is None:
        _mcp_client = MCPClient()
    return _mcp_client


# ─── CONNECTION IMPLEMENTATIONS ──────────────────────────────────────────

class MCPServerConnection:
    """Base class for MCP server connections."""

    def __init__(self, name: str):
        self.name = name
        self.connected = False

    async def connect(self):
        raise NotImplementedError

    async def disconnect(self):
        self.connected = False

    async def list_tools(self) -> list[MCPTool]:
        raise NotImplementedError

    async def call_tool(self, name: str, args: dict) -> Any:
        raise NotImplementedError


class StdioConnection(MCPServerConnection):
    """MCP connection via stdio subprocess."""

    def __init__(self, name: str, command: list[str], env: dict[str, str]):
        super().__init__(name)
        self.command = command
        self.env = env
        self.process = None
        self._request_id = 0

    async def connect(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **self.env},
        )
        # Send initialize
        await self._send_request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "ales-client", "version": "7.0"},
        })
        # Send initialized notification
        await self._send_notification("notifications/initialized", {})
        self.connected = True

    async def disconnect(self):
        if self.process:
            self.process.terminate()
            await self.process.wait()
        self.connected = False

    async def _send_request(self, method: str, params: dict) -> dict:
        self._request_id += 1
        request = {"jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params}
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        await self.process.stdin.drain()

        # Read response
        line = await self.process.stdout.readline()
        return json.loads(line.decode())

    async def _send_notification(self, method: str, params: dict):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        await self.process.stdin.drain()

    async def list_tools(self) -> list[MCPTool]:
        response = await self._send_request("tools/list", {})
        tools = []
        for t in response.get("result", {}).get("tools", []):
            tools.append(MCPTool(
                name=t["name"],
                description=t["description"],
                input_schema=t["inputSchema"],
            ))
        return tools

    async def call_tool(self, name: str, args: dict) -> Any:
        response = await self._send_request("tools/call", {"name": name, "arguments": args})
        if "error" in response:
            raise MCPToolError(response["error"]["message"])
        return response["result"]["content"][0]["text"]


class HttpConnection(MCPServerConnection):
    """MCP connection via HTTP."""

    def __init__(self, name: str, url: str):
        super().__init__(name)
        self.url = url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=30.0)

    async def connect(self):
        # Test connection
        resp = await self.client.post(f"{self.url}/mcp", json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}},
        })
        resp.raise_for_status()
        self.connected = True

    async def disconnect(self):
        await self.client.aclose()
        self.connected = False

    async def list_tools(self) -> list[MCPTool]:
        resp = await self.client.post(f"{self.url}/mcp", json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
        })
        resp.raise_for_status()
        data = resp.json()
        tools = []
        for t in data.get("result", {}).get("tools", []):
            tools.append(MCPTool(
                name=t["name"],
                description=t["description"],
                input_schema=t["inputSchema"],
            ))
        return tools

    async def call_tool(self, name: str, args: dict) -> Any:
        resp = await self.client.post(f"{self.url}/mcp", json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        })
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            raise MCPToolError(data["error"]["message"])
        return data["result"]["content"][0]["text"]


class WebSocketConnection(MCPServerConnection):
    """MCP connection via WebSocket."""

    def __init__(self, name: str, url: str):
        super().__init__(name)
        self.url = url
        self.ws = None
        self._request_id = 0
        self._pending: dict[int, asyncio.Future] = {}

    async def connect(self):
        self.ws = await websockets.connect(self.url)
        # Start listener
        asyncio.create_task(self._listen())

        # Send initialize
        await self._send_request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
        })
        # Send initialized notification
        await self._send_notification("notifications/initialized", {})
        self.connected = True

    async def _listen(self):
        async for message in self.ws:
            try:
                data = json.loads(message)
                if "id" in data and data["id"] in self._pending:
                    future = self._pending.pop(data["id"])
                    future.set_result(data)
            except json.JSONDecodeError as e:
                logger.error("WS message JSON decode error: %s", e)
            except KeyError as e:
                logger.error("WS message key error: %s", e)

    async def _send_request(self, method: str, params: dict) -> dict:
        self._request_id += 1
        future = asyncio.Future()
        self._pending[self._request_id] = future

        request = {"jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params}
        await self.ws.send(json.dumps(request))

        response = await asyncio.wait_for(future, timeout=30.0)
        return response

    async def _send_notification(self, method: str, params: dict):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        await self.ws.send(json.dumps(request))

    async def disconnect(self):
        if self.ws:
            await self.ws.close()
        self.connected = False

    async def list_tools(self) -> list[MCPTool]:
        response = await self._send_request("tools/list", {})
        tools = []
        for t in response.get("result", {}).get("tools", []):
            tools.append(MCPTool(
                name=t["name"],
                description=t["description"],
                input_schema=t["inputSchema"],
            ))
        return tools

    async def call_tool(self, name: str, args: dict) -> Any:
        response = await self._send_request("tools/call", {"name": name, "arguments": args})
        if "error" in response:
            raise MCPToolError(response["error"]["message"])
        return response["result"]["content"][0]["text"]