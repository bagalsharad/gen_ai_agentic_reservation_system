"""
Inventory Agent — manages real-time room availability via inventory-mcp.

Responsibilities:
  1. Check available rooms for any date range and property
  2. Hold rooms atomically to prevent double-booking (15-minute TTL)
  3. Release holds when guests don't confirm
  4. Update inventory counts after reservations or PMS sync events
"""
import asyncio
import json
import os
from contextlib import asynccontextmanager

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
}

SYSTEM_PROMPT = """You are an Inventory Management Agent for a hotel reservation system. You manage real-time room availability across all properties. You can: check available rooms for any date range and property, hold rooms atomically to prevent double-booking (15-minute TTL), release holds when guests don't confirm, and update inventory counts after reservations or PMS sync events. Always verify availability before presenting options — never fabricate room counts. A hold must be obtained before any reservation is confirmed."""


# ---------------------------------------------------------------------------
# Inventory Agent
# ---------------------------------------------------------------------------

class InventoryAgent:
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
        Run a single conversation turn with the inventory agent.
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
    agent = InventoryAgent()

    async with agent._connect_server("inventory", MCP_SERVERS["inventory"]) as inv_session:
        agent.all_tools = await agent._load_tools_from_session(inv_session, "inventory")

        history = []
        print("Inventory Agent ready. Type 'exit' to quit.\n")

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
