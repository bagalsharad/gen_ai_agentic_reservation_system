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
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

GUEST_SERVICE_URL = os.getenv("GUEST_SERVICE_URL", "http://localhost:8004")

server = Server("guest-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_guest_profile",
            description=(
                "Retrieve a guest profile by guest_id (UUID) or email address. "
                "At least one of guest_id or email must be provided. "
                "Returns full profile including loyalty tier and preferences."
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
                "Update guest profile fields. Only provided fields will be updated; "
                "omit fields that should not change."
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
                "Retrieve loyalty information for a guest: current points balance, "
                "loyalty tier, and total stays."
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
                "Apply or update guest preferences (e.g., bed type, floor preferences, "
                "dietary requirements, special needs). Merges with existing preferences."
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


async def _get_guest_profile(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    email = args.get("email")

    if not guest_id and not email:
        return [TextContent(type="text", text="Provide guest_id or email")]

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            if guest_id:
                url = f"{GUEST_SERVICE_URL}/guests/{guest_id}"
                resp = await client.get(url)
            else:
                resp = await client.get(
                    f"{GUEST_SERVICE_URL}/guests",
                    params={"email": email},
                )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Guest not found: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _update_profile(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.pop("guest_id")
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.patch(
                f"{GUEST_SERVICE_URL}/guests/{guest_id}",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Update failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _get_loyalty_points(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args["guest_id"]
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(f"{GUEST_SERVICE_URL}/guests/{guest_id}")
            resp.raise_for_status()
            data = resp.json()
            loyalty_info = {
                "guest_id": data.get("id"),
                "loyalty_tier": data.get("loyalty_tier"),
                "loyalty_points": data.get("loyalty_points"),
                "total_stays": data.get("total_stays"),
            }
            return [TextContent(type="text", text=json.dumps(loyalty_info, indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Guest not found: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _apply_preferences(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args["guest_id"]
    preferences = args["preferences"]
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.patch(
                f"{GUEST_SERVICE_URL}/guests/{guest_id}",
                json={"preferences": preferences},
            )
            resp.raise_for_status()
            data = resp.json()
            result = {
                "guest_id": data.get("id"),
                "preferences": data.get("preferences"),
                "message": "Preferences applied successfully",
            }
            return [TextContent(type="text", text=json.dumps(result, indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Apply preferences failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
