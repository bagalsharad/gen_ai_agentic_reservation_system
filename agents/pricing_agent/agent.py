"""
Pricing Agent — specialized revenue management agent connecting to pricing-mcp.

Flow:
  1. Receive revenue manager query (rates / promotions / yield optimization)
  2. Call pricing-mcp tools as needed
  3. Present rate details clearly with base rate, discounts, and adjusted rate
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
    "pricing": StdioServerParameters(
        command="python",
        args=["mcp-servers/pricing-mcp/server.py"],
        env={
            "PRICING_SERVICE_URL": os.getenv("PRICING_SERVICE_URL", "http://localhost:8003"),
        },
    ),
}

SYSTEM_PROMPT = """You are a Revenue Management Agent for a hotel reservation system. You help revenue managers optimize pricing, apply promotions, and analyze demand. You can: get current rates for any room type and date range, apply loyalty tier discounts, create promotional rate overrides, run yield optimization based on occupancy levels, and retrieve rate plan details. Always present rates clearly with the base rate, any discount applied, and the final adjusted rate."""


# ---------------------------------------------------------------------------
# Agent class
# ---------------------------------------------------------------------------

class PricingAgent:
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
        """Route tool call to the pricing MCP server session."""
        tool_to_server = {
            "get_rates": "pricing",
            "get_rate_plan": "pricing",
            "apply_promotion": "pricing",
            "run_yield_optimization": "pricing",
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
        Run a single conversation turn with the pricing agent.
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
# CLI entry point
# ---------------------------------------------------------------------------

async def main():
    agent = PricingAgent()

    async with agent._connect_server("pricing", MCP_SERVERS["pricing"]) as pricing_session:
        agent.all_tools = await agent._load_tools_from_session(pricing_session, "pricing")

        history = []
        print("Pricing Agent ready. Type 'exit' to quit.\n")

        while True:
            user_input = input("Revenue Manager: ").strip()
            if user_input.lower() in ("exit", "quit"):
                break
            if not user_input:
                continue

            reply, history = await agent.run_conversation(user_input, history)
            print(f"\nAgent: {reply}\n")


if __name__ == "__main__":
    asyncio.run(main())
