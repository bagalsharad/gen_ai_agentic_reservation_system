"""
pricing-mcp: MCP server for dynamic pricing and rate plan operations.

Tools:
  - get_rates              → get current rate for a room type and date range
  - get_rate_plan          → retrieve rate plan(s) by ID or property
  - apply_promotion        → create a limited-time discount rate override
  - run_yield_optimization → run yield optimization based on occupancy
"""
import asyncio
import json
import os
import re
import sys
import time as _time
from datetime import datetime as _dt
from typing import Any, cast

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

PRICING_SERVICE_URL = os.getenv("PRICING_SERVICE_URL", "http://localhost:8003")

server = Server("pricing-mcp")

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
    resp = await _get_client().get(f"{PRICING_SERVICE_URL}{path}", params=params)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


@_retry
async def _post(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().post(f"{PRICING_SERVICE_URL}{path}", json=body)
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


def _cache_get(key: str, ttl: float = _CACHE_TTL) -> Any | None:
    entry = _cache.get(key)
    if entry and _time.monotonic() - entry[1] < ttl:
        return entry[0]
    _cache.pop(key, None)
    return None


def _cache_set(key: str, value: Any) -> None:
    _cache[key] = (value, _time.monotonic())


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
            name="get_rates",
            description=(
                "Get the current rate for a room type and date range. "
                "**Call this before `hold_room`** to obtain the rate_plan_id needed for "
                "`create_reservation`. Applies loyalty discounts automatically."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string", "description": "UUID of the property"},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                        "description": "Type of room",
                    },
                    "check_in": {"type": "string", "description": "Check-in date YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "Check-out date YYYY-MM-DD"},
                    "channel": {
                        "type": "string",
                        "enum": ["direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"],
                        "description": "Booking channel (default: direct)",
                    },
                    "guest_tier": {
                        "type": "string",
                        "enum": ["silver", "gold", "platinum", "titanium", "ambassador"],
                        "description": "Guest loyalty tier for discount application",
                    },
                },
                "required": ["property_id", "room_type", "check_in", "check_out"],
            },
        ),
        Tool(
            name="get_rate_plan",
            description=(
                "Retrieve a specific rate plan by ID, or list all rate plans for a property. "
                "Returns cancellation policy and channel restrictions."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "rate_plan_id": {
                        "type": "string",
                        "description": "UUID of a specific rate plan (use this OR property_id)",
                    },
                    "property_id": {
                        "type": "string",
                        "description": "UUID of the property to list all rate plans for",
                    },
                },
            },
        ),
        Tool(
            name="apply_promotion",
            description=(
                "Create a limited-time promotional discount rate override. "
                "Uses a cached rate plan lookup to minimize HTTP calls."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string", "description": "UUID of the property"},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                    },
                    "start_date": {"type": "string", "description": "Promotion start date YYYY-MM-DD"},
                    "end_date": {"type": "string", "description": "Promotion end date YYYY-MM-DD"},
                    "discount_pct": {
                        "type": "number",
                        "description": "Discount percentage (e.g. 15 for 15% off)",
                        "minimum": 0.1,
                        "maximum": 99.0,
                    },
                    "channel": {
                        "type": "string",
                        "description": "Optional channel to restrict promotion to",
                    },
                },
                "required": ["property_id", "room_type", "start_date", "end_date", "discount_pct"],
            },
        ),
        Tool(
            name="run_yield_optimization",
            description=(
                "Suggest an optimized rate based on current occupancy. "
                "Occupancy > 85% → +25%, > 70% → +10%, < 40% → -10%."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "property_id": {"type": "string", "description": "UUID of the property"},
                    "room_type": {
                        "type": "string",
                        "enum": ["standard", "deluxe", "suite", "junior_suite", "presidential"],
                    },
                    "check_in": {"type": "string", "description": "Check-in date YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "Check-out date YYYY-MM-DD"},
                    "current_occupancy_pct": {
                        "type": "number",
                        "description": "Current occupancy percentage (0–100)",
                        "minimum": 0,
                        "maximum": 100,
                    },
                },
                "required": [
                    "property_id", "room_type", "check_in", "check_out", "current_occupancy_pct"
                ],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "get_rates":
        return await _get_rates(arguments)
    elif name == "get_rate_plan":
        return await _get_rate_plan(arguments)
    elif name == "apply_promotion":
        return await _apply_promotion(arguments)
    elif name == "run_yield_optimization":
        return await _run_yield_optimization(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def _get_rates(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    room_type = args.get("room_type")
    check_in = args.get("check_in")
    check_out = args.get("check_out")
    channel = args.get("channel", "direct")
    guest_tier = args.get("guest_tier")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be a valid date in YYYY-MM-DD format", 400, False)
    if not _ok_date(check_out):
        return _err("check_out must be a valid date in YYYY-MM-DD format", 400, False)

    cache_key = f"rate:{property_id}:{room_type}:{check_in}:{check_out}:{channel}:{guest_tier}"
    cached = _cache_get(cache_key, 30.0)
    if cached is not None:
        return [TextContent(type="text", text=json.dumps(cached))]

    params: dict[str, Any] = {
        "property_id": property_id,
        "room_type": room_type,
        "check_in": check_in,
        "check_out": check_out,
        "channel": channel,
    }
    if guest_tier:
        params["guest_tier"] = guest_tier

    try:
        resp = await _get("/rates", params=params)
        resp.raise_for_status()
        data = resp.json()
        _cache_set(cache_key, data)
        return [TextContent(type="text", text=json.dumps(data))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _get_rate_plan(args: dict[str, Any]) -> list[TextContent]:
    rate_plan_id = args.get("rate_plan_id")
    property_id = args.get("property_id")

    if not rate_plan_id and not property_id:
        return _err("Provide rate_plan_id or property_id", 400, False)

    if rate_plan_id:
        if not _ok_uuid(rate_plan_id):
            return _err("rate_plan_id must be a valid UUID", 400, False)
        try:
            resp = await _get(f"/rate-plans/{rate_plan_id}")
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json()))]
        except httpx.HTTPStatusError as e:
            return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
        except Exception as e:
            return _err(str(e), retryable=True)
    else:
        if not _ok_uuid(property_id):
            return _err("property_id must be a valid UUID", 400, False)

        cache_key = f"plans:{property_id}"
        cached = _cache_get(cache_key, 60.0)
        if cached is not None:
            return [TextContent(type="text", text=json.dumps(cached))]

        try:
            resp = await _get("/rate-plans", params={"property_id": property_id})
            resp.raise_for_status()
            data = resp.json()
            _cache_set(cache_key, data)
            return [TextContent(type="text", text=json.dumps(data))]
        except httpx.HTTPStatusError as e:
            return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
        except Exception as e:
            return _err(str(e), retryable=True)


async def _apply_promotion(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    start_date = args.get("start_date")
    end_date = args.get("end_date")
    discount_pct = args.get("discount_pct")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(start_date):
        return _err("start_date must be a valid date in YYYY-MM-DD format", 400, False)
    if not _ok_date(end_date):
        return _err("end_date must be a valid date in YYYY-MM-DD format", 400, False)
    if discount_pct is None or not (0.1 <= float(discount_pct) <= 99.0):
        return _err("discount_pct must be between 0.1 and 99.0", 400, False)

    # Cache-first rate plan lookup
    plans = _cache_get(f"plans:{property_id}", 60.0)
    if plans is None:
        try:
            resp = await _get("/rate-plans", params={"property_id": property_id})
            resp.raise_for_status()
            plans = resp.json()
            _cache_set(f"plans:{property_id}", plans)
        except httpx.HTTPStatusError as e:
            return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
        except Exception as e:
            return _err(str(e), retryable=True)

    if not plans:
        return _err(
            f"No rate plans found for property {property_id}. Create a rate plan first.",
            404,
            False,
        )

    rate_plan_id = plans[0]["id"]
    discount_pct_f = float(discount_pct)
    demand_factor = round(1.0 - (discount_pct_f / 100.0), 4)

    default_rates = {
        "standard": 199.00,
        "deluxe": 299.00,
        "suite": 499.00,
        "junior_suite": 699.00,
        "presidential": 1499.00,
    }
    base_rate = default_rates.get(args.get("room_type", ""), 199.00)

    channel_multipliers: dict[str, float] = {}
    channel = args.get("channel")
    if channel:
        channel_multipliers[channel] = 1.0

    payload = {
        "rate_plan_id": rate_plan_id,
        "property_id": property_id,
        "room_type": args["room_type"],
        "start_date": start_date,
        "end_date": end_date,
        "base_rate": base_rate,
        "channel_multipliers": channel_multipliers,
        "demand_factor": demand_factor,
        "min_rate": 50.0,
        "max_rate": base_rate * 2,
    }

    try:
        resp = await _post("/rate-overrides", body=payload)
        resp.raise_for_status()
        result = resp.json()
        result["promotion_discount_pct"] = discount_pct_f
        # Invalidate rate cache for this property
        _cache_del_prefix(f"rate:{property_id}:")
        return [TextContent(type="text", text=json.dumps(result))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _run_yield_optimization(args: dict[str, Any]) -> list[TextContent]:
    property_id = args.get("property_id")
    check_in = args.get("check_in")
    check_out = args.get("check_out")

    if not _ok_uuid(property_id):
        return _err("property_id must be a valid UUID", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be a valid date in YYYY-MM-DD format", 400, False)
    if not _ok_date(check_out):
        return _err("check_out must be a valid date in YYYY-MM-DD format", 400, False)

    try:
        resp = await _post("/yield-optimization", body=args)
        resp.raise_for_status()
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
        r = await _get_client().get(f"{PRICING_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[pricing-mcp] service health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[pricing-mcp] service unreachable at startup: {exc}", file=sys.stderr)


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
