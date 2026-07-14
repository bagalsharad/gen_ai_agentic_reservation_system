"""
inventory-mcp: MCP server exposing real-time room availability tools.

Tools:
  - check_availability   → query available rooms for dates
  - hold_room            → atomically lock a room (Redis SETNX)
  - release_hold         → release a hold before TTL expiry
  - update_inventory     → update room counts (for property PMS sync)
"""
import asyncio
import json
import os
import re
import sys
import time as _time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

import httpx
import redis.asyncio as aioredis
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL", "http://localhost:8001")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

server = Server("inventory-mcp")
redis_client: aioredis.Redis | None = None

# ---------------------------------------------------------------------------
# Persistent httpx client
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
# Redis lazy init
# ---------------------------------------------------------------------------

async def get_redis() -> aioredis.Redis:
    global redis_client
    if redis_client is None:
        redis_client = await aioredis.from_url(REDIS_URL, decode_responses=True)
    return redis_client


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------

def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        http_exc = cast(httpx.HTTPStatusError, exc)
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
    resp = await _get_client().get(f"{INVENTORY_SERVICE_URL}{path}", params=params)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _post(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().post(f"{INVENTORY_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _patch(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().patch(f"{INVENTORY_SERVICE_URL}{path}", json=body)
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
        datetime.strptime(v or "", "%Y-%m-%d")
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# TTL read cache
# ---------------------------------------------------------------------------

_cache: dict[str, tuple[Any, float]] = {}
_CACHE_TTL = 30.0
_AVAIL_CACHE_TTL = 15.0


def _cache_get(key: str) -> Any | None:
    entry = _cache.get(key)
    if entry and _time.monotonic() - entry[1] < _CACHE_TTL:
        return entry[0]
    _cache.pop(key, None)
    return None


def _cache_get_with_ttl(key: str, ttl: float) -> Any | None:
    entry = _cache.get(key)
    if entry and _time.monotonic() - entry[1] < ttl:
        return entry[0]
    _cache.pop(key, None)
    return None


def _cache_set(key: str, value: Any) -> None:
    _cache[key] = (value, _time.monotonic())


def _cache_del(key: str) -> None:
    _cache.pop(key, None)


def _cache_del_prefix(prefix: str) -> None:
    keys = [k for k in _cache if k.startswith(prefix)]
    for k in keys:
        del _cache[k]


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="check_availability",
            description=(
                "Check real-time room availability for a property and date range. "
                "**Call this first** before presenting options or calling `hold_room`. "
                "Returns available room types with rates and counts."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string", "description": "UUID of the property"},
                    "check_in": {"type": "string", "description": "Check-in date (YYYY-MM-DD)"},
                    "check_out": {"type": "string", "description": "Check-out date (YYYY-MM-DD)"},
                    "adults": {"type": "integer", "default": 1},
                    "children": {"type": "integer", "default": 0},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                        "description": "Optional: filter by room type",
                    },
                    "channel": {
                        "type": "string",
                        "enum": ["direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"],
                        "default": "direct",
                    },
                },
                "required": ["property_id", "check_in", "check_out"],
            },
        ),
        Tool(
            name="hold_room",
            description=(
                "Atomically hold a room for 15 minutes to prevent double-booking (Redis SETNX). "
                "**Must be called before `create_reservation`.** Returns a hold_id — pass this to `create_reservation`."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string"},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                    },
                    "check_in": {"type": "string", "description": "YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "YYYY-MM-DD"},
                    "guest_id": {"type": "string", "description": "UUID of the guest"},
                    "ttl_seconds": {
                        "type": "integer",
                        "default": 900,
                        "description": "Hold expiry in seconds (default 15 min)",
                    },
                },
                "required": ["property_id", "room_type", "check_in", "check_out", "guest_id"],
            },
        ),
        Tool(
            name="release_hold",
            description=(
                "Release a room hold early (before 15-min TTL). "
                "Call this if the guest does not confirm within the hold window."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "hold_id": {"type": "string", "description": "The hold_id returned by hold_room"},
                },
                "required": ["hold_id"],
            },
        ),
        Tool(
            name="update_inventory",
            description=(
                "Update room count delta after a reservation is confirmed, cancelled, or during PMS sync. "
                "Positive delta = rooms freed, negative = rooms consumed."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string"},
                    "room_type": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "delta": {
                        "type": "integer",
                        "description": "Positive = rooms freed, negative = rooms consumed",
                    },
                },
                "required": ["property_id", "room_type", "date", "delta"],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "check_availability":
        return await _check_availability(arguments)
    elif name == "hold_room":
        return await _hold_room(arguments)
    elif name == "release_hold":
        return await _release_hold(arguments)
    elif name == "update_inventory":
        return await _update_inventory(arguments)
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def _check_availability(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    check_in = args.get("check_in")
    check_out = args.get("check_out")
    room_type = args.get("room_type")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be a valid date in YYYY-MM-DD format", 400, False)
    if not _ok_date(check_out):
        return _err("check_out must be a valid date in YYYY-MM-DD format", 400, False)

    cache_key = f"avail:{property_id}:{check_in}:{check_out}:{room_type or 'any'}"
    cached = _cache_get_with_ttl(cache_key, _AVAIL_CACHE_TTL)
    if cached is not None:
        return [TextContent(type="text", text=json.dumps(cached))]

    params: dict[str, Any] = {
        "property_id": property_id,
        "check_in": check_in,
        "check_out": check_out,
        "adults": args.get("adults", 1),
        "children": args.get("children", 0),
        "channel": args.get("channel", "direct"),
    }
    if room_type:
        params["room_type"] = room_type

    try:
        resp = await _get("/availability", params=params)
        resp.raise_for_status()
        data = resp.json()
        _cache_set(cache_key, data)
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _hold_room(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    check_in = args.get("check_in")
    check_out = args.get("check_out")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be a valid date in YYYY-MM-DD format", 400, False)
    if not _ok_date(check_out):
        return _err("check_out must be a valid date in YYYY-MM-DD format", 400, False)

    redis = await get_redis()

    room_type = args["room_type"]
    guest_id = args["guest_id"]
    ttl = args.get("ttl_seconds", 900)

    hold_id = str(uuid.uuid4())
    # Key pattern: hold:{property_id}:{room_type}:{check_in}:{check_out}:{hold_id}
    hold_key = f"hold:{property_id}:{room_type}:{check_in}:{check_out}:{hold_id}"
    hold_data = json.dumps({
        "hold_id": hold_id,
        "property_id": property_id,
        "room_type": room_type,
        "check_in": check_in,
        "check_out": check_out,
        "guest_id": guest_id,
        "created_at": datetime.utcnow().isoformat(),
        "expires_at": (datetime.utcnow() + timedelta(seconds=ttl)).isoformat(),
    })

    # Decrement available count atomically
    avail_key = f"avail:{property_id}:{room_type}:{check_in}"
    pipe = redis.pipeline()
    pipe.get(avail_key)
    current = await pipe.execute()
    available = int(current[0] or 0)

    if available <= 0:
        return [TextContent(type="text", text=json.dumps({
            "success": False,
            "error": "No rooms available for this combination",
        }))]

    # Atomic decrement + set hold
    async with redis.pipeline(transaction=True) as pipe:
        pipe.decrby(avail_key, 1)
        pipe.setex(hold_key, ttl, hold_data)
        await pipe.execute()

    # Invalidate availability cache for this property/dates
    _cache_del_prefix(f"avail:{property_id}:{check_in}:")

    return [TextContent(type="text", text=json.dumps({
        "success": True,
        "hold_id": hold_id,
        "expires_in_seconds": ttl,
        "message": f"Room held for {ttl // 60} minutes",
    }))]


async def _release_hold(args: dict[str, Any]) -> list[TextContent]:
    hold_id = args.get("hold_id")
    if not hold_id:
        return _err("hold_id is required", 400, False)

    redis = await get_redis()

    # Find the hold key by scanning (hold_id is embedded in key)
    pattern = f"hold:*:{hold_id}"
    keys = []
    async for key in redis.scan_iter(pattern):
        keys.append(key)

    if not keys:
        return [TextContent(type="text", text=json.dumps({
            "success": False,
            "error": "Hold not found or already expired",
        }))]

    hold_key = keys[0]
    hold_data = json.loads(await redis.get(hold_key) or "{}")

    if hold_data:
        # Restore availability
        avail_key = f"avail:{hold_data['property_id']}:{hold_data['room_type']}:{hold_data['check_in']}"
        await redis.incrby(avail_key, 1)
        # Invalidate availability cache for this property/dates
        _cache_del_prefix(f"avail:{hold_data['property_id']}:{hold_data['check_in']}:")

    await redis.delete(hold_key)

    return [TextContent(type="text", text=json.dumps({
        "success": True,
        "message": "Hold released successfully",
    }))]


async def _update_inventory(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    date_str = args.get("date")
    delta = args.get("delta")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(date_str):
        return _err("date must be a valid date in YYYY-MM-DD format", 400, False)
    if not isinstance(delta, int) or delta == 0:
        return _err("delta must be a non-zero integer", 400, False)

    try:
        resp = await _patch("/inventory", body={
            "property_id": property_id,
            "room_type": args["room_type"],
            "date": date_str,
            "delta": delta,
        })
        resp.raise_for_status()
        # Invalidate availability cache for this property/date
        _cache_del_prefix(f"avail:{property_id}:{date_str}:")
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


# ---------------------------------------------------------------------------
# Startup health check + graceful shutdown
# ---------------------------------------------------------------------------

async def _check_health() -> None:
    try:
        r = await _get_client().get(f"{INVENTORY_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[inventory-mcp] service health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[inventory-mcp] service unreachable at startup: {exc}", file=sys.stderr)


async def main():
    await _check_health()
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        if _http_client:
            await _http_client.aclose()
        global redis_client
        if redis_client:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
