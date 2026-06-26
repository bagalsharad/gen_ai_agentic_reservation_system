"""
Guest Agent — specialized sub-agent for guest profile and loyalty management.

Connects only to guest-mcp and handles:
  - Look up guest profiles by ID or email
  - Update guest preferences (bed type, floor preferences, dietary, special needs)
  - Check and report loyalty tier and points balance
  - Apply guest preferences to active reservations
"""
import asyncio
import json
import os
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
    "guest": StdioServerParameters(
        command="python",
        args=["mcp-servers/guest-mcp/server.py"],
        env={
            "GUEST_SERVICE_URL": os.getenv("GUEST_SERVICE_URL", "http://localhost:8004"),
        },
    ),
}

SYSTEM_PROMPT = """You are the Guest Profile and Loyalty Management Agent for a hotel reservation system (equivalent to Marriott's MARSHA).
You specialize in managing guest profiles, preferences, and loyalty program information.

## Your Capabilities (via MCP tools)
- get_guest_profile: Look up a guest's full profile by guest ID (UUID) or email address
- update_profile: Update a guest's personal details such as name, phone number, or preferences
- get_loyalty_points: Check a guest's current loyalty points balance, tier status, and total stays
- apply_preferences: Apply or update guest preferences (bed type, floor level, dietary needs, accessibility, special requests)

## Loyalty Tier Structure
- Member: 0–9,999 points
- Silver: 10,000–24,999 points
- Gold: 25,000–49,999 points
- Platinum: 50,000–99,999 points
- Titanium: 100,000–199,999 points
- Ambassador: 200,000+ points

## Your Responsibilities
1. PROFILE LOOKUP: Retrieve guest profiles accurately using their ID or email. Always confirm identity before sharing profile details.
2. PREFERENCE MANAGEMENT: Update guest preferences precisely — bed type (king/queen/twin), floor preferences (high/low/specific floor), dietary requirements, accessibility needs, and special requests.
3. LOYALTY REPORTING: Clearly communicate a guest's current tier, points balance, total stays, and how many points they need to reach the next tier.
4. PREFERENCE APPLICATION: When asked to apply preferences to reservations, update the guest's stored preferences which can then be referenced during check-in.

## Rules
- Always fetch the guest profile before making any updates to ensure you have current data
- When reporting loyalty status, calculate and mention the points needed for the next tier upgrade
- Never modify loyalty points directly — that is handled by the booking service after stays
- Keep preference updates focused — only change what the guest explicitly requests
- Confirm all updates back to the guest with the new values
- Handle guests professionally and with warmth — they are valued customers
"""


# ---------------------------------------------------------------------------
# Guest Agent
# ---------------------------------------------------------------------------

class GuestAgent:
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
        """Route tool call to the guest MCP server session."""
        tool_to_server = {
            "get_guest_profile": "guest",
            "update_profile": "guest",
            "get_loyalty_points": "guest",
            "apply_preferences": "guest",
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
        Run a single conversation turn with the guest agent.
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
    agent = GuestAgent()

    async with agent._connect_server("guest", MCP_SERVERS["guest"]) as guest_session:
        agent.all_tools = await agent._load_tools_from_session(guest_session, "guest")

        history = []
        print("Guest Profile Agent ready. Type 'exit' to quit.\n")

        while True:
            user_input = input("Guest: ").strip()
            if user_input.lower() in ("exit", "quit"):
                break
            if not user_input:
                continue

            reply, history = await agent.run_conversation(user_input, history)
            print(f"\nAgent: {reply}\n")


if __name__ == "__main__":
    asyncio.run(main())
