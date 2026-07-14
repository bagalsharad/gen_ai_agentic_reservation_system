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
import sys
from datetime import datetime as _dt
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception  # type: ignore[import-untyped]
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8005")

server = Server("notify-mcp")

# ---------------------------------------------------------------------------
# Persistent HTTP client
# ---------------------------------------------------------------------------

_http_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _http_client


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------

def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500  # type: ignore[union-attr]
    return False


_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
    retry=retry_if_exception(_is_retryable),
    reraise=True,
)


@_retry
async def _post(path: str, body: dict) -> httpx.Response:
    resp = await _get_client().post(f"{NOTIFICATION_SERVICE_URL}{path}", json=body)
    if resp.status_code >= 500:
        resp.raise_for_status()
    return resp


# ---------------------------------------------------------------------------
# Error helper
# ---------------------------------------------------------------------------

def _err(msg: str, code: int = 500, retryable: bool = False) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps({
        "error": msg[:300], "code": code, "retryable": retryable,
    }))]


# ---------------------------------------------------------------------------
# Input validation helpers
# ---------------------------------------------------------------------------

def _ok_date(v: str | None) -> bool:
    try:
        _dt.strptime(v or "", "%Y-%m-%d")
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Tools list
# ---------------------------------------------------------------------------

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="send_confirmation",
            description=(
                "Send booking confirmation email/SMS to guest. "
                "**Call after `create_reservation` succeeds.** "
                "Requires the confirmation_number from the reservation response."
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
                "Send pre-arrival reminder. "
                "Typically called 1–3 days before check-in date."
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
            description=(
                "Send cancellation notice to guest. "
                "**Call after `cancel_reservation` succeeds.**"
            ),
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


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

async def _send_confirmation(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    guest_email = args.get("guest_email", "")
    total_amount = args.get("total_amount")
    check_in = args.get("check_in")
    check_out = args.get("check_out")

    if not guest_id:
        return _err("guest_id is required", 400, False)
    if "@" not in guest_email:
        return _err("guest_email must contain '@'", 400, False)
    if total_amount is None or total_amount <= 0:
        return _err("total_amount must be > 0", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be YYYY-MM-DD", 400, False)
    if not _ok_date(check_out):
        return _err("check_out must be YYYY-MM-DD", 400, False)

    try:
        resp = await _post("/notifications/confirmation", args)
        resp.raise_for_status()
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _send_sms(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    phone_number = args.get("phone_number")

    if not guest_id:
        return _err("guest_id is required", 400, False)
    if not phone_number:
        return _err("phone_number is required", 400, False)

    try:
        resp = await _post("/notifications/sms", args)
        resp.raise_for_status()
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _send_reminder(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    guest_email = args.get("guest_email", "")
    check_in = args.get("check_in")

    if not guest_id:
        return _err("guest_id is required", 400, False)
    if "@" not in guest_email:
        return _err("guest_email must contain '@'", 400, False)
    if not _ok_date(check_in):
        return _err("check_in must be YYYY-MM-DD", 400, False)

    try:
        resp = await _post("/notifications/reminder", args)
        resp.raise_for_status()
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


async def _send_cancellation(args: dict[str, Any]) -> list[TextContent]:
    guest_id = args.get("guest_id")
    guest_email = args.get("guest_email", "")

    if not guest_id:
        return _err("guest_id is required", 400, False)
    if "@" not in guest_email:
        return _err("guest_email must contain '@'", 400, False)

    try:
        resp = await _post("/notifications/cancellation", args)
        resp.raise_for_status()
        return [TextContent(type="text", text=json.dumps(resp.json()))]
    except httpx.HTTPStatusError as e:
        return _err(e.response.text[:300], e.response.status_code, e.response.status_code >= 500)
    except Exception as e:
        return _err(str(e), retryable=True)


# ---------------------------------------------------------------------------
# Startup health check + graceful shutdown
# ---------------------------------------------------------------------------

async def _check_health() -> None:
    try:
        r = await _get_client().get(f"{NOTIFICATION_SERVICE_URL}/health/live", timeout=5.0)
        if r.status_code != 200:
            print(f"[notify-mcp] health check: HTTP {r.status_code}", file=sys.stderr)
    except Exception as exc:
        print(f"[notify-mcp] unreachable at startup: {exc}", file=sys.stderr)


async def main():
    await _check_health()
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        if _http_client:
            await _http_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
