"""
booking-mcp: MCP server for reservation CRUD operations.

Tools:
  - create_reservation   → create a confirmed reservation
  - modify_reservation   → update dates, occupancy, or requests
  - cancel_reservation   → cancel with policy check
  - get_reservation      → fetch reservation by ID or confirmation number
"""
import asyncio
import json
import os
import re
import sys
import time as _time
from datetime import datetime as _dt
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

BOOKING_SERVICE_URL = os.getenv("BOOKING_SERVICE_URL", "http://localhost:8002")

server = Server("booking-mcp")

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
    resp = await _get_client().get(f"{BOOKING_SERVICE_URL}{path}", params=params)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _post(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().post(f"{BOOKING_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _patch(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().patch(f"{BOOKING_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _delete(path: str, body: dict | None = None) -> httpx.Response:
    resp = await _get_client().delete(f"{BOOKING_SERVICE_URL}{path}", json=body)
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


def _ok_date(v: str | None) -> bool:
    try:
        _dt.strptime(v or "", "%Y-%m-%d")
        return True
    except ValueError:
        return False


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
            name="create_reservation",
            description=(
                "Create a confirmed reservation. **Must be called after `hold_room` succeeds** "
                "(include the hold_id it returns). Returns confirmation_number and full reservation details."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string"},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                    },
                    "rate_plan_id": {"type": "string"},
                    "guest_id": {"type": "string"},
                    "check_in": {"type": "string", "description": "YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "YYYY-MM-DD"},
                    "adults": {"type": "integer", "default": 1},
                    "children": {"type": "integer", "default": 0},
                    "channel": {
                        "type": "string",
                        "enum": ["direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"],
                        "default": "direct",
                    },
                    "special_requests": {"type": "string", "default": ""},
                    "hold_id": {
                        "type": "string",
                        "description": "The hold_id from inventory-mcp hold_room call",
                    },
                },
                "required": [
                    "property_id", "room_type", "rate_plan_id",
                    "guest_id", "check_in", "check_out", "hold_id",
                ],
            },
        ),
        Tool(
            name="modify_reservation",
            description=(
                "Modify an existing reservation. Only modifiable fields are accepted; "
                "omit fields that should not change."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "string"},
                    "check_in": {"type": "string", "description": "New check-in date YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "New check-out date YYYY-MM-DD"},
                    "adults": {"type": "integer"},
                    "children": {"type": "integer"},
                    "special_requests": {"type": "string"},
                },
                "required": ["reservation_id"],
            },
        ),
        Tool(
            name="cancel_reservation",
            description=(
                "Cancel a reservation. Returns cancellation fee based on rate plan policy. "
                "Automatically restores inventory to the available pool."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "string"},
                    "reason": {"type": "string", "description": "Cancellation reason"},
                    "cancelled_by": {
                        "type": "string",
                        "enum": ["guest", "property", "system"],
                        "default": "guest",
                    },
                },
                "required": ["reservation_id"],
            },
        ),
        Tool(
            name="get_reservation",
            description=(
                "Retrieve a reservation by its ID or confirmation number. "
                "Use this to look up an existing booking before modifying or cancelling."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {
                        "type": "string",
                        "description": "UUID of the reservation (use this OR confirmation_number)",
                    },
                    "confirmation_number": {
                        "type": "string",
                        "description": "Human-readable confirmation number (e.g. MRS-20261207-ABCD)",
                    },
                },
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------
@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "create_reservation":
        return await _create_reservation(arguments)
    elif name == "modify_reservation":
        return await _modify_reservation(arguments)
    elif name == "cancel_reservation":
        return await _cancel_reservation(arguments)
    elif name == "get_reservation":
        return await _get_reservation(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
async def _create_reservation(args: dict[str, Any]) -> list[TextContent]:
    if not _ok_uuid(args.get("property_id")):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_uuid(args.get("guest_id")):
        return _err("guest_id must be a valid UUID", 400, False)
    if not _ok_date(args.get("check_in")):
        return _err("check_in must be YYYY-MM-DD", 400, False)
    if not _ok_date(args.get("check_out")):
        return _err("check_out must be YYYY-MM-DD", 400, False)
    if not args.get("hold_id"):
        return _err("hold_id is required — call hold_room first", 400, False)
    try:
        resp = await _post("/reservations", args)
        resp.raise_for_status()
        data = resp.json()
        # Invalidate any cached lookups for this reservation after creation
        reservation_id = data.get("reservation_id") or data.get("id")
        if reservation_id:
            _cache_del(f"res:{reservation_id}")
        confirmation_number = data.get("confirmation_number")
        if confirmation_number:
            _cache_del(f"res:conf:{confirmation_number}")
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _modify_reservation(args: dict[str, Any]) -> list[TextContent]:
    reservation_id = args.get("reservation_id")
    if not reservation_id:
        return _err("reservation_id is required", 400, False)
    body = {k: v for k, v in args.items() if k != "reservation_id"}
    if "check_in" in body and not _ok_date(body["check_in"]):
        return _err("check_in must be YYYY-MM-DD", 400, False)
    if "check_out" in body and not _ok_date(body["check_out"]):
        return _err("check_out must be YYYY-MM-DD", 400, False)
    try:
        resp = await _patch(f"/reservations/{reservation_id}", body)
        resp.raise_for_status()
        # Invalidate cache for this reservation
        _cache_del(f"res:{reservation_id}")
        data = resp.json()
        confirmation_number = data.get("confirmation_number")
        if confirmation_number:
            _cache_del(f"res:conf:{confirmation_number}")
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _cancel_reservation(args: dict[str, Any]) -> list[TextContent]:
    reservation_id = args.get("reservation_id")
    if not reservation_id:
        return _err("reservation_id is required", 400, False)
    body = {k: v for k, v in args.items() if k != "reservation_id"}
    try:
        resp = await _delete(f"/reservations/{reservation_id}", body)
        resp.raise_for_status()
        # Invalidate cache for this reservation
        _cache_del(f"res:{reservation_id}")
        data = resp.json()
        confirmation_number = data.get("confirmation_number")
        if confirmation_number:
            _cache_del(f"res:conf:{confirmation_number}")
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _get_reservation(args: dict[str, Any]) -> list[TextContent]:
    if "reservation_id" in args:
        reservation_id = args["reservation_id"]
        cache_key = f"res:{reservation_id}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return [TextContent(type="text", text=json.dumps(cached))]
        try:
            resp = await _get(f"/reservations/{reservation_id}")
            resp.raise_for_status()
            data = resp.json()
            _cache_set(cache_key, data)
            return [TextContent(type="text", text=json.dumps(data))]
        except httpx.HTTPStatusError as e:
            return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
        except Exception as e:
            return _err(str(e), retryable=True)
    elif "confirmation_number" in args:
        confirmation_number = args["confirmation_number"]
        cache_key = f"res:conf:{confirmation_number}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return [TextContent(type="text", text=json.dumps(cached))]
        try:
            resp = await _get("/reservations", params={"confirmation_number": confirmation_number})
            resp.raise_for_status()
            data = resp.json()
            _cache_set(cache_key, data)
            return [TextContent(type="text", text=json.dumps(data))]
        except httpx.HTTPStatusError as e:
            return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
        except Exception as e:
            return _err(str(e), retryable=True)
    else:
        return _err("Provide reservation_id or confirmation_number", 400, False)


# ---------------------------------------------------------------------------
# Startup health check
# ---------------------------------------------------------------------------
async def _check_health() -> None:
    try:
        r = await _get_client().get(f"{BOOKING_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[booking-mcp] service health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[booking-mcp] service unreachable at startup: {exc}", file=sys.stderr)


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
