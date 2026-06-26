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
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

PRICING_SERVICE_URL = os.getenv("PRICING_SERVICE_URL", "http://localhost:8003")

server = Server("pricing-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_rates",
            description=(
                "Get current rate for a room type and date range, with loyalty discounts applied."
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
                "Retrieve a specific rate plan by ID, or list all rate plans for a property."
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
                "Create a limited-time promotional discount rate override for a room type. "
                "Applies the discount as a demand_factor reduction."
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
                "Run yield optimization for a property and room type based on current occupancy. "
                "Returns a suggested rate with demand factor applied."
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
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            params = {
                "property_id": args["property_id"],
                "room_type": args["room_type"],
                "check_in": args["check_in"],
                "check_out": args["check_out"],
            }
            if "channel" in args:
                params["channel"] = args["channel"]
            if "guest_tier" in args:
                params["guest_tier"] = args["guest_tier"]

            resp = await client.get(f"{PRICING_SERVICE_URL}/rates", params=params)
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Rate lookup failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _get_rate_plan(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            if "rate_plan_id" in args and args["rate_plan_id"]:
                resp = await client.get(
                    f"{PRICING_SERVICE_URL}/rate-plans/{args['rate_plan_id']}"
                )
            elif "property_id" in args and args["property_id"]:
                resp = await client.get(
                    f"{PRICING_SERVICE_URL}/rate-plans",
                    params={"property_id": args["property_id"]},
                )
            else:
                return [TextContent(type="text", text="Provide rate_plan_id or property_id")]

            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Rate plan lookup failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _apply_promotion(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            property_id = args["property_id"]

            # Fetch a rate plan for this property to get a valid rate_plan_id
            plans_resp = await client.get(
                f"{PRICING_SERVICE_URL}/rate-plans",
                params={"property_id": property_id},
            )
            plans_resp.raise_for_status()
            plans = plans_resp.json()

            if not plans:
                return [TextContent(
                    type="text",
                    text=f"No rate plans found for property {property_id}. Create a rate plan first.",
                )]

            rate_plan_id = plans[0]["id"]
            discount_pct = float(args["discount_pct"])
            demand_factor = round(1.0 - (discount_pct / 100.0), 4)

            # Derive a default base_rate from the room type
            default_rates = {
                "standard": 199.00,
                "deluxe": 299.00,
                "suite": 499.00,
                "junior_suite": 699.00,
                "presidential": 1499.00,
            }
            base_rate = default_rates.get(args["room_type"], 199.00)

            channel_multipliers = {}
            if "channel" in args and args["channel"]:
                channel_multipliers[args["channel"]] = 1.0

            payload = {
                "rate_plan_id": rate_plan_id,
                "property_id": property_id,
                "room_type": args["room_type"],
                "start_date": args["start_date"],
                "end_date": args["end_date"],
                "base_rate": base_rate,
                "channel_multipliers": channel_multipliers,
                "demand_factor": demand_factor,
                "min_rate": 50.0,
                "max_rate": base_rate * 2,
            }

            resp = await client.post(
                f"{PRICING_SERVICE_URL}/rate-overrides",
                json=payload,
            )
            resp.raise_for_status()
            result = resp.json()
            result["promotion_discount_pct"] = discount_pct
            return [TextContent(type="text", text=json.dumps(result, indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Promotion failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def _run_yield_optimization(args: dict[str, Any]) -> list[TextContent]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(
                f"{PRICING_SERVICE_URL}/yield-optimization",
                json=args,
            )
            resp.raise_for_status()
            return [TextContent(type="text", text=json.dumps(resp.json(), indent=2))]
        except httpx.HTTPStatusError as e:
            return [TextContent(type="text", text=f"Yield optimization failed: {e.response.text}")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
