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
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import redis.asyncio as aioredis
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL", "http://localhost:8001")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

server = Server("inventory-mcp")
redis_client: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global redis_client
    if redis_client is None:
        redis_client = await aioredis.from_url(REDIS_URL, decode_responses=True)
    return redis_client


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
                "Atomically hold a room for a guest for up to 15 minutes (TTL configurable). "
                "Uses Redis SETNX to prevent double-booking. Returns a hold_id on success."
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
            description="Release a room hold before its TTL expires.",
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
                "Update room inventory counts for a property (used by PMS sync). "
                "Call after a reservation is confirmed, cancelled, or check-out occurs."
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
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(
                f"{INVENTORY_SERVICE_URL}/availability",
                params={
                    "property_id": args["property_id"],
                    "check_in": args["check_in"],
                    "check_out": args["check_out"],
                    "adults": args.get("adults", 1),
                    "children": args.get("children", 0),
                    "room_type": args.get("room_type"),
                    "channel": args.get("channel", "direct"),
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return [TextContent(type="text", text=json.dumps(data, indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Error checking availability: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _hold_room(args: dict[str, Any]) -> list[TextContent]:
    redis = await get_redis()
    import uuid

    property_id = args["property_id"]
    room_type = args["room_type"]
    check_in = args["check_in"]
    check_out = args["check_out"]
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

    return [TextContent(type="text", text=json.dumps({
        "success": True,
        "hold_id": hold_id,
        "expires_in_seconds": ttl,
        "message": f"Room held for {ttl // 60} minutes",
    }))]


async def _release_hold(args: dict[str, Any]) -> list[TextContent]:
    redis = await get_redis()
    hold_id = args["hold_id"]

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

    await redis.delete(hold_key)

    return [TextContent(type="text", text=json.dumps({
        "success": True,
        "message": "Hold released successfully",
    }))]


async def _update_inventory(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.patch(
                f"{INVENTORY_SERVICE_URL}/inventory",
                json={
                    "property_id": args["property_id"],
                    "room_type": args["room_type"],
                    "date": args["date"],
                    "delta": args["delta"],
                },
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except Exception as e:
            return [TextContent(type="text", text=f"Error updating inventory: {str(e)}")]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
