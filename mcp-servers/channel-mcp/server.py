"""
channel-mcp: MCP server for channel distribution operations.

Tools:
  - get_channel_config  → get channel distribution config for a property
  - sync_channel        → trigger a channel sync event (availability/rate update)
  - get_sync_log        → retrieve channel sync history
"""
import asyncio
import json
import os
import re
import sys
import time as _time
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

CHANNEL_SERVICE_URL = os.getenv("CHANNEL_SERVICE_URL", "http://localhost:8006")

server = Server("channel-mcp")

# ---------------------------------------------------------------------------
# Persistent HTTP client
# ---------------------------------------------------------------------------
_http_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _http_client


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------
def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        http_exc: httpx.HTTPStatusError = exc
        return http_exc.response.status_code >= 500
    return False


_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
    retry=retry_if_exception(_is_retryable),
    reraise=True,
)


@_retry
async def _get(path: str, params: dict | None = None) -> httpx.Response:
    resp = await _get_client().get(f"{CHANNEL_SERVICE_URL}{path}", params=params)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _post(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().post(f"{CHANNEL_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


# ---------------------------------------------------------------------------
# Structured error helper
# ---------------------------------------------------------------------------
def _err(msg: str, code: int = 500, retryable: bool = False) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps({
        "error": msg[:300], "code": code, "retryable": retryable,
    }))]


# ---------------------------------------------------------------------------
# Input validation helpers
# ---------------------------------------------------------------------------
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I
)


def _ok_uuid(v: str | None) -> bool:
    return bool(v and _UUID_RE.match(v))


# ---------------------------------------------------------------------------
# TTL read cache
# ---------------------------------------------------------------------------
_cache: dict[str, tuple[Any, float]] = {}
_CACHE_TTL = 30.0


def _cache_get(key: str) -> Any | None:
    entry = _cache.get(key)
    if entry and _time.monotonic() - entry[1] < _CACHE_TTL:
        return entry[0]
    _cache.pop(key, None)
    return None


def _cache_set(key: str, value: Any) -> None:
    _cache[key] = (value, _time.monotonic())


def _cache_del(key: str) -> None:
    _cache.pop(key, None)


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------
@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_channel_config",
            description="Get channel distribution configuration for a property (OTA, GDS, direct).",
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {
                        "type": "string",
                        "description": "UUID of the property to retrieve channel config for",
                    },
                },
                "required": ["property_id"],
            },
        ),
        Tool(
            name="sync_channel",
            description=(
                "Trigger a channel sync event (availability or rate update to OTA/GDS). "
                "Call after creating or cancelling a reservation to push availability changes to OTA/GDS."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string"},
                    "channel": {
                        "type": "string",
                        "enum": ["direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"],
                    },
                    "event_type": {
                        "type": "string",
                        "enum": ["availability_update", "rate_update", "reservation_received"],
                    },
                    "payload": {
                        "type": "object",
                        "description": "Optional event payload (e.g. updated rates or availability counts)",
                    },
                },
                "required": ["property_id", "channel", "event_type"],
            },
        ),
        Tool(
            name="get_sync_log",
            description=(
                "Retrieve the channel sync history for a property, optionally filtered by channel. "
                "Returns the last 50 sync events."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string"},
                    "channel": {
                        "type": "string",
                        "enum": ["direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"],
                        "description": "Optional: filter log by a specific channel",
                    },
                },
                "required": ["property_id"],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------
@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "get_channel_config":
        return await _get_channel_config(arguments)
    elif name == "sync_channel":
        return await _sync_channel(arguments)
    elif name == "get_sync_log":
        return await _get_sync_log(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
async def _get_channel_config(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    cache_key = f"channel_config:{property_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return [TextContent(type="text", text=json.dumps(cached))]
    try:
        resp = await _get("/channels", params={"property_id": property_id})
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            data = data[:50]
        _cache_set(cache_key, data)
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _sync_channel(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not args.get("channel"):
        return _err("channel is required", 400, False)
    if not args.get("event_type"):
        return _err("event_type is required", 400, False)
    try:
        resp = await _post("/channels/sync", args)
        resp.raise_for_status()
        # Invalidate cached channel config for this property after a sync
        _cache_del(f"channel_config:{property_id}")
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _get_sync_log(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    params: dict[str, str] = {"property_id": str(property_id), "limit": "50"}
    if args.get("channel"):
        params["channel"] = str(args["channel"])
    try:
        resp = await _get("/channels/sync-log", params=params)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            data = data[:50]
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


# ---------------------------------------------------------------------------
# Startup health check
# ---------------------------------------------------------------------------
async def _check_health() -> None:
    try:
        r = await _get_client().get(f"{CHANNEL_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[channel-mcp] service health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[channel-mcp] service unreachable at startup: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
async def main():
    await _check_health()
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        if _http_client:
            await _http_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
