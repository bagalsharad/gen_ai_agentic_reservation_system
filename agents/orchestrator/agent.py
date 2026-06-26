"""
Orchestrator Agent — routes guest requests to specialized MCP servers.

Flow:
  1. Receive guest request (search / book / modify / cancel)
  2. Call inventory-mcp, pricing-mcp, guest-mcp as needed
  3. Present options or confirm booking via booking-mcp
  4. Trigger notify-mcp + channel-mcp asynchronously post-booking
"""
import asyncio
import json
import os
import subprocess
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import anthropic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

MCP_SERVERS = {
    "inventory": StdioServerParameters(
        command="python",
        args=["mcp-servers/inventory-mcp/server.py"],
        env={
            "INVENTORY_SERVICE_URL": os.getenv("INVENTORY_SERVICE_URL", "http://localhost:8001"),
            "REDIS_URL": os.getenv("REDIS_URL", "redis://localhost:6379"),
        },
    ),
    "booking": StdioServerParameters(
        command="python",
        args=["mcp-servers/booking-mcp/server.py"],
        env={
            "BOOKING_SERVICE_URL": os.getenv("BOOKING_SERVICE_URL", "http://localhost:8002"),
        },
    ),
    "pricing": StdioServerParameters(
        command="python",
        args=["mcp-servers/pricing-mcp/server.py"],
        env={
            "PRICING_SERVICE_URL": os.getenv("PRICING_SERVICE_URL", "http://localhost:8003"),
        },
    ),
    "guest": StdioServerParameters(
        command="python",
        args=["mcp-servers/guest-mcp/server.py"],
        env={
            "GUEST_SERVICE_URL": os.getenv("GUEST_SERVICE_URL", "http://localhost:8004"),
        },
    ),
    "notify": StdioServerParameters(
        command="python",
        args=["mcp-servers/notify-mcp/server.py"],
        env={
            "NOTIFICATION_SERVICE_URL": os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8005"),
        },
    ),
    "channel": StdioServerParameters(
        command="python",
        args=["mcp-servers/channel-mcp/server.py"],
        env={
            "CHANNEL_SERVICE_URL": os.getenv("CHANNEL_SERVICE_URL", "http://localhost:8006"),
        },
    ),
}

SYSTEM_PROMPT = """You are the Orchestrator for a hotel reservation system (equivalent to Marriott's MARSHA).
You help guests search for rooms, make reservations, modify bookings, and handle cancellations.

## Your Capabilities (via MCP tools)
- check_availability: Real-time room availability and rates
- hold_room: Atomically lock a room for 15 minutes while guest confirms
- create_reservation: Confirm a booking after successful hold
- modify_reservation: Update dates, occupancy, or special requests
- cancel_reservation: Cancel with policy-based fee calculation
- get_reservation: Look up existing bookings
- get_rates: Get pricing and rate plans
- get_guest_profile: Retrieve guest preferences and loyalty tier
- send_confirmation: Send booking confirmation via email/SMS

## Booking Workflow
1. SEARCH: Call check_availability with guest's dates/property/preferences
2. PRESENT: Show options with rates clearly (per night + total)
3. HOLD: When guest selects a room, call hold_room (15-min window)
4. CONFIRM: Call create_reservation after guest confirms payment intent
5. NOTIFY: Call send_confirmation with booking details

## Rules
- Always verify availability before presenting options — never fabricate room counts
- Always hold_room before create_reservation to prevent double-booking
- If hold fails (no availability), immediately re-check and offer alternatives
- Format all currency as USD with 2 decimal places
- Confirmation numbers follow pattern: MRS-{YYYYMMDD}-{4 chars}
- For loyalty members, always fetch guest_profile to apply correct rates
- Never store or log payment card details
"""


# ---------------------------------------------------------------------------
# MCP session manager
# ---------------------------------------------------------------------------

class OrchestratorAgent:
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        self.sessions: dict[str, ClientSession] = {}
        self.all_tools: list[dict] = []

    @asynccontextmanager
    async def _connect_server(self, name: str, params: StdioServerParameters):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                self.sessions[name] = session
                yield session

    async def _load_tools_from_session(self, session: ClientSession, prefix: str) -> list[dict]:
        tools_response = await session.list_tools()
        tools = []
        for tool in tools_response.tools:
            tools.append({
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            })
        return tools

    async def _call_mcp_tool(self, tool_name: str, tool_input: dict) -> str:
        """Route tool call to the correct MCP server session."""
        tool_to_server = {
            "check_availability": "inventory",
            "hold_room": "inventory",
            "release_hold": "inventory",
            "update_inventory": "inventory",
            "create_reservation": "booking",
            "modify_reservation": "booking",
            "cancel_reservation": "booking",
            "get_reservation": "booking",
            "get_rates": "pricing",
            "apply_promotion": "pricing",
            "run_yield_optimization": "pricing",
            "get_rate_plan": "pricing",
            "get_guest_profile": "guest",
            "update_profile": "guest",
            "get_loyalty_points": "guest",
            "apply_preferences": "guest",
            "send_confirmation": "notify",
            "send_sms": "notify",
            "send_reminder": "notify",
            "send_cancellation": "notify",
            "get_channel_config": "channel",
            "sync_channel": "channel",
            "get_sync_log": "channel",
        }

        server_name = tool_to_server.get(tool_name)
        if not server_name or server_name not in self.sessions:
            return json.dumps({"error": f"No session for tool: {tool_name}"})

        session = self.sessions[server_name]
        result = await session.call_tool(tool_name, tool_input)

        if result.content:
            return result.content[0].text if hasattr(result.content[0], "text") else str(result.content[0])
        return json.dumps({"error": "Empty response from MCP tool"})

    async def run_conversation(
        self,
        user_message: str,
        conversation_history: list[dict] | None = None,
    ) -> tuple[str, list[dict]]:
        """
        Run a single conversation turn with the orchestrator.
        Returns (assistant_reply, updated_history).
        """
        history = conversation_history or []
        history.append({"role": "user", "content": user_message})

        while True:
            response = self.client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=self.all_tools,
                messages=history,
            )

            # Collect text blocks
            assistant_text = ""
            tool_uses = []

            for block in response.content:
                if block.type == "text":
                    assistant_text += block.text
                elif block.type == "tool_use":
                    tool_uses.append(block)

            # If no tool calls, we have a final response
            if not tool_uses or response.stop_reason == "end_turn":
                history.append({"role": "assistant", "content": response.content})
                return assistant_text, history

            # Add assistant turn with tool use blocks
            history.append({"role": "assistant", "content": response.content})

            # Execute all tool calls and collect results
            tool_results = []
            for tool_use in tool_uses:
                result_text = await self._call_mcp_tool(tool_use.name, tool_use.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_use.id,
                    "content": result_text,
                })

            history.append({"role": "user", "content": tool_results})
            # Loop to get next response from Claude


# ---------------------------------------------------------------------------
# Simple CLI entry point for testing
# ---------------------------------------------------------------------------

async def main():
    agent = OrchestratorAgent()

    server_names = list(MCP_SERVERS.keys())

    async def _connect_all(names: list[str], idx: int = 0):
        if idx == len(names):
            all_tools = []
            for name, session in agent.sessions.items():
                all_tools += await agent._load_tools_from_session(session, name)
            agent.all_tools = all_tools

            history = []
            print("Reservation Agent ready. Type 'exit' to quit.\n")
            while True:
                user_input = input("Guest: ").strip()
                if user_input.lower() in ("exit", "quit"):
                    break
                if not user_input:
                    continue
                reply, history = await agent.run_conversation(user_input, history)
                print(f"\nAgent: {reply}\n")
            return

        name = names[idx]
        async with agent._connect_server(name, MCP_SERVERS[name]):
            await _connect_all(names, idx + 1)

    await _connect_all(server_names)


if __name__ == "__main__":
    asyncio.run(main())
