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
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

CHANNEL_SERVICE_URL = os.getenv("CHANNEL_SERVICE_URL", "http://localhost:8006")

server = Server("channel-mcp")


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
            description="Trigger a channel sync event (availability or rate update to OTA/GDS).",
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
            description="Retrieve the channel sync history for a property, optionally filtered by channel.",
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


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    if name == "get_channel_config":
        return await _get_channel_config(arguments)
    elif name == "sync_channel":
        return await _sync_channel(arguments)
    elif name == "get_sync_log":
        return await _get_sync_log(arguments)
    return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def _get_channel_config(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(
                f"{CHANNEL_SERVICE_URL}/channels",
                params={"property_id": args["property_id"]},
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Channel config lookup failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _sync_channel(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{CHANNEL_SERVICE_URL}/channels/sync",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Channel sync failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _get_sync_log(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            params: dict[str, str] = {"property_id": args["property_id"]}
            if "channel" in args and args["channel"]:
                params["channel"] = args["channel"]
            resp = await client.get(
                f"{CHANNEL_SERVICE_URL}/channels/sync-log",
                params=params,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Sync log lookup failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
