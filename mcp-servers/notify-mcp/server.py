"""
notify-mcp: MCP server for notification operations.

Tools:
  - send_confirmation  → send booking confirmation email
  - send_sms           → send SMS message
  - send_reminder      → send pre-arrival reminder
  - send_cancellation  → send cancellation notice
"""
import asyncio
import json
import os
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8005")

server = Server("notify-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="send_confirmation",
            description=(
                "Send a booking confirmation email to the guest. "
                "Call this after a reservation is successfully created."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "string"},
                    "guest_id": {"type": "string"},
                    "confirmation_number": {"type": "string"},
                    "guest_name": {"type": "string"},
                    "guest_email": {"type": "string"},
                    "check_in": {"type": "string", "description": "YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "YYYY-MM-DD"},
                    "room_type": {"type": "string"},
                    "total_amount": {"type": "number"},
                    "property_name": {"type": "string", "default": "Hotel Property"},
                },
                "required": [
                    "reservation_id", "guest_id", "confirmation_number",
                    "guest_name", "guest_email", "check_in", "check_out",
                    "room_type", "total_amount",
                ],
            },
        ),
        Tool(
            name="send_sms",
            description="Send an SMS message to a guest's phone number.",
            inputSchema={
                "type": "object",
                "properties": {
                    "guest_id": {"type": "string"},
                    "phone_number": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["guest_id", "phone_number", "message"],
            },
        ),
        Tool(
            name="send_reminder",
            description=(
                "Send a pre-arrival reminder email to the guest "
                "a specified number of days before check-in."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "string"},
                    "guest_id": {"type": "string"},
                    "guest_name": {"type": "string"},
                    "guest_email": {"type": "string"},
                    "check_in": {"type": "string", "description": "YYYY-MM-DD"},
                    "property_name": {"type": "string", "default": "Hotel Property"},
                    "days_until_arrival": {"type": "integer", "default": 1},
                },
                "required": ["reservation_id", "guest_id", "guest_name", "guest_email", "check_in"],
            },
        ),
        Tool(
            name="send_cancellation",
            description="Send a cancellation notice to the guest after a reservation is cancelled.",
            inputSchema={
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "string"},
                    "guest_id": {"type": "string"},
                    "confirmation_number": {"type": "string"},
                    "guest_name": {"type": "string"},
                    "guest_email": {"type": "string"},
                    "cancellation_fee": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": [
                    "reservation_id", "guest_id", "confirmation_number",
                    "guest_name", "guest_email",
                ],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "send_confirmation":
        return await _send_confirmation(arguments)
    elif name == "send_sms":
        return await _send_sms(arguments)
    elif name == "send_reminder":
        return await _send_reminder(arguments)
    elif name == "send_cancellation":
        return await _send_cancellation(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def _send_confirmation(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{NOTIFICATION_SERVICE_URL}/notifications/confirmation",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Confirmation failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _send_sms(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{NOTIFICATION_SERVICE_URL}/notifications/sms",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"SMS failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _send_reminder(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{NOTIFICATION_SERVICE_URL}/notifications/reminder",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Reminder failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _send_cancellation(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{NOTIFICATION_SERVICE_URL}/notifications/cancellation",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Cancellation notice failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
