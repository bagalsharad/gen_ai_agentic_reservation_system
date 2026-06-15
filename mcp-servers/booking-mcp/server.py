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
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

BOOKING_SERVICE_URL = os.getenv("BOOKING_SERVICE_URL", "http://localhost:8002")

server = Server("booking-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="create_reservation",
            description=(
                "Create a confirmed hotel reservation. Call this after hold_room succeeds. "
                "Returns a confirmation_number and full reservation details."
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
                "Automatically releases inventory back to available pool."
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
            description="Retrieve a reservation by its ID or confirmation number.",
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


async def _create_reservation(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{BOOKING_SERVICE_URL}/reservations",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Booking failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _modify_reservation(args: dict[str, Any]) -> list[TextContent]:
    reservation_id = args.pop("reservation_id")
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.patch(
                f"{BOOKING_SERVICE_URL}/reservations/{reservation_id}",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Modification failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _cancel_reservation(args: dict[str, Any]) -> list[TextContent]:
    reservation_id = args.pop("reservation_id")
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.delete(
                f"{BOOKING_SERVICE_URL}/reservations/{reservation_id}",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Cancellation failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _get_reservation(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            if "reservation_id" in args:
                url = f"{BOOKING_SERVICE_URL}/reservations/{args['reservation_id']}"
                resp = await client.get(url)
            elif "confirmation_number" in args:
                resp = await client.get(
                    f"{BOOKING_SERVICE_URL}/reservations",
                    params={"confirmation_number": args["confirmation_number"]},
                )
            else:
                return [TextContent(type="text", text="Provide reservation_id or confirmation_number")]
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Not found: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
