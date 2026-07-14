"""
guest-mcp: MCP server for guest profile and loyalty operations.

Tools:
  - get_guest_profile   → fetch guest by ID or email
  - update_profile      → update guest profile fields
  - get_loyalty_points  → fetch loyalty info for a guest
  - apply_preferences   → update guest preferences
"""
import asyncio
import json
import os
import re
import sys
import time as _time
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception  # type: ignore[import-untyped]
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

GUEST_SERVICE_URL = os.getenv("GUEST_SERVICE_URL", "http://localhost:8004")

server = Server("guest-mcp")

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
        return exc.response.status_code >= 500  # type: ignore[union-attr]
    return False


_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
    retry=retry_if_exception(_is_retryable),
    reraise=True,
)


@_retry
async def _get(path: str, params: dict | None = None) -> httpx.Response:
    resp = await _get_client().get(f"{GUEST_SERVICE_URL}{path}", params=params)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _patch(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().patch(f"{GUEST_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


# ---------------------------------------------------------------------------
# Error helper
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
# Tools list
# ---------------------------------------------------------------------------

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_guest_profile",
            description=(
                "Look up a guest profile by UUID or email. "
                "**Call this before `create_reservation`** to get the guest_id and loyalty tier "
                "for pricing discounts."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "guest_id": {
                        "type": "string",
                        "description": "UUID of the guest",
                    },
                    "email": {
                        "type": "string",
                        "description": "Email address of the guest",
                    },
                },
            },
        ),
        Tool(
            name="update_profile",
            description=(
                "Update guest contact/profile fields. "
                "Omit any field that should not change."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "guest_id": {"type": "string", "description": "UUID of the guest"},
                    "first_name": {"type": "string"},
                    "last_name": {"type": "string"},
                    "phone": {"type": "string"},
                    "preferences": {
                        "type": "object",
                        "description": "Guest preferences as a JSON object",
                    },
                },
                "required": ["guest_id"],
            },
        ),
        Tool(
            name="get_loyalty_points",
            description=(
                "Returns loyalty tier and points balance for a guest. "
                "Uses cached profile data when available — no extra network call "
                "if `get_guest_profile` was called recently."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "guest_id": {"type": "string", "description": "UUID of the guest"},
                },
                "required": ["guest_id"],
            },
        ),
        Tool(
            name="apply_preferences",
            description=(
                "Update guest stay preferences (bed type, floor, dietary needs). "
                "Merges with existing preferences — unspecified keys are preserved."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "guest_id": {"type": "string", "description": "UUID of the guest"},
                    "preferences": {
                        "type": "object",
                        "description": "Preferences to apply, e.g. {\"bed_type\": \"king\", \"floor\": \"high\"}",
                    },
                },
                "required": ["guest_id", "preferences"],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------

@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "get_guest_profile":
        return await _get_guest_profile(arguments)
    elif name == "update_profile":
        return await _update_profile(arguments)
    elif name == "get_loyalty_points":
        return await _get_loyalty_points(arguments)
    elif name == "apply_preferences":
        return await _apply_preferences(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

async def _get_guest_profile(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    email = args.get("email")

    if not guest_id and not email:
        return _err("Provide guest_id or email", 400, False)

    # Try cache first (by guest_id only)
    if guest_id:
        if not _ok_uuid(guest_id):
            return _err("guest_id must be a valid UUID", 400, False)
        cached = _cache_get(f"guest:{guest_id}")
        if cached is not None:
            return [TextContent(type="text", text=json.dumps(cached))]

    try:
        if guest_id:
            resp = await _get(f"/guests/{guest_id}")
        else:
            resp = await _get("/guests", {"email": email})
        resp.raise_for_status()
        data = resp.json()
        # Cache by guest_id from response
        if isinstance(data, dict) and data.get("id"):
            _cache_set(f"guest:{data['id']}", data)
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _update_profile(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    if not _ok_uuid(guest_id):
        return _err("guest_id must be a valid UUID", 400, False)

    body = {k: v for k, v in args.items() if k != "guest_id"}
    try:
        resp = await _patch(f"/guests/{guest_id}", body)
        resp.raise_for_status()
        data = resp.json()
        _cache_del(f"guest:{guest_id}")
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _get_loyalty_points(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    if not _ok_uuid(guest_id):
        return _err("guest_id must be a valid UUID", 400, False)

    # Try to serve from cached guest profile
    cached = _cache_get(f"guest:{guest_id}")
    if cached is not None:
        loyalty_info = {
            "guest_id": cached.get("id"),
            "loyalty_tier": cached.get("loyalty_tier"),
            "loyalty_points": cached.get("loyalty_points"),
            "total_stays": cached.get("total_stays"),
        }
        return [TextContent(type="text", text=json.dumps(loyalty_info))]

    # Cache miss — fetch full profile and cache it
    try:
        resp = await _get(f"/guests/{guest_id}")
        resp.raise_for_status()
        data = resp.json()
        _cache_set(f"guest:{guest_id}", data)
        loyalty_info = {
            "guest_id": data.get("id"),
            "loyalty_tier": data.get("loyalty_tier"),
            "loyalty_points": data.get("loyalty_points"),
            "total_stays": data.get("total_stays"),
        }
        return [TextContent(type="text", text=json.dumps(loyalty_info))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _apply_preferences(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    preferences = args.get("preferences")

    if not _ok_uuid(guest_id):
        return _err("guest_id must be a valid UUID", 400, False)
    if not isinstance(preferences, dict):
        return _err("preferences must be a JSON object", 400, False)

    try:
        resp = await _patch(f"/guests/{guest_id}", {"preferences": preferences})
        resp.raise_for_status()
        data = resp.json()
        _cache_del(f"guest:{guest_id}")
        result = {
            "guest_id": data.get("id"),
            "preferences": data.get("preferences"),
            "message": "Preferences applied successfully",
        }
        return [TextContent(type="text", text=json.dumps(result))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


# ---------------------------------------------------------------------------
# Startup health check + graceful shutdown
# ---------------------------------------------------------------------------

async def _check_health() -> None:
    try:
        r = await _get_client().get(f"{GUEST_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[guest-mcp] health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[guest-mcp] unreachable at startup: {exc}", file=sys.stderr)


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
