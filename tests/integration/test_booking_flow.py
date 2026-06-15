"""
Full booking lifecycle integration test.

Covers: availability → create → fetch → modify → cancel
"""
import pytest
import pytest_asyncio
from uuid import uuid4

from .conftest import (
    AUTH_HEADERS,
    CHECK_IN,
    CHECK_OUT,
    PROPERTY_ID,
    RATE_PLAN_ID,
)


@pytest.mark.asyncio
async def test_availability(inventory_client):
    resp = await inventory_client.get(
        "/availability",
        params={
            "property_id": PROPERTY_ID,
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
            "adults": 2,
        },
    )
    assert resp.status_code == 200
    slots = resp.json()
    assert isinstance(slots, list)
    assert len(slots) > 0
    slot = slots[0]
    assert "room_type" in slot
    assert slot["rooms_available"] > 0
    assert slot["rate_per_night"] > 0
    assert slot["nights"] == 3


@pytest.mark.asyncio
async def test_availability_bad_dates(inventory_client):
    resp = await inventory_client.get(
        "/availability",
        params={
            "property_id": PROPERTY_ID,
            "check_in": "2026-09-18",
            "check_out": "2026-09-15",  # before check_in
        },
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_full_lifecycle(booking_client, inventory_client):
    # 1. Create reservation
    guest_id = str(uuid4())
    create_resp = await booking_client.post(
        "/reservations",
        json={
            "property_id": PROPERTY_ID,
            "room_type": "deluxe",
            "rate_plan_id": RATE_PLAN_ID,
            "guest_id": guest_id,
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
            "adults": 2,
            "children": 0,
            "channel": "direct",
            "special_requests": "High floor please",
            "hold_id": f"test-hold-{uuid4()}",
            "rate_per_night": 299.00,
        },
        headers=AUTH_HEADERS,
    )
    assert create_resp.status_code == 201
    res = create_resp.json()
    assert res["status"] == "confirmed"
    assert res["confirmation_number"].startswith("MRS-")
    assert res["total_amount"] == pytest.approx(897.00)
    reservation_id = res["id"]
    conf_number = res["confirmation_number"]

    # 2. Fetch by ID
    fetch_resp = await booking_client.get(f"/reservations/{reservation_id}")
    assert fetch_resp.status_code == 200
    assert fetch_resp.json()["confirmation_number"] == conf_number

    # 3. Fetch by confirmation number
    search_resp = await booking_client.get(
        "/reservations", params={"confirmation_number": conf_number}
    )
    assert search_resp.status_code == 200
    assert search_resp.json()[0]["id"] == reservation_id

    # 4. Modify special requests
    modify_resp = await booking_client.patch(
        f"/reservations/{reservation_id}",
        json={"special_requests": "High floor, extra pillows"},
        headers=AUTH_HEADERS,
    )
    assert modify_resp.status_code == 200
    assert modify_resp.json()["special_requests"] == "High floor, extra pillows"

    # 5. Cancel
    cancel_resp = await booking_client.delete(
        f"/reservations/{reservation_id}",
        json={"reason": "Change of plans", "cancelled_by": "guest"},
        headers=AUTH_HEADERS,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    # 6. Verify cannot modify after cancel
    remodify_resp = await booking_client.patch(
        f"/reservations/{reservation_id}",
        json={"special_requests": "Should fail"},
        headers=AUTH_HEADERS,
    )
    assert remodify_resp.status_code == 409


@pytest.mark.asyncio
async def test_special_requests_html_stripped(booking_client):
    guest_id = str(uuid4())
    resp = await booking_client.post(
        "/reservations",
        json={
            "property_id": PROPERTY_ID,
            "room_type": "standard",
            "rate_plan_id": RATE_PLAN_ID,
            "guest_id": guest_id,
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
            "adults": 1,
            "channel": "direct",
            "special_requests": "<script>alert('xss')</script>High floor",
            "hold_id": f"test-hold-{uuid4()}",
            "rate_per_night": 199.00,
        },
        headers=AUTH_HEADERS,
    )
    assert resp.status_code == 201
    assert "<script>" not in resp.json()["special_requests"]
    assert "High floor" in resp.json()["special_requests"]


@pytest.mark.asyncio
async def test_auth_required_for_write(booking_client):
    resp = await booking_client.post(
        "/reservations",
        json={
            "property_id": PROPERTY_ID,
            "room_type": "deluxe",
            "rate_plan_id": RATE_PLAN_ID,
            "guest_id": str(uuid4()),
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
            "adults": 1,
            "channel": "direct",
            "hold_id": "no-auth-hold",
            "rate_per_night": 299.00,
        },
        # No headers — should reject
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_inventory_update_requires_auth(inventory_client):
    resp = await inventory_client.patch(
        "/inventory",
        json={
            "property_id": PROPERTY_ID,
            "room_type": "deluxe",
            "date": CHECK_IN,
            "delta": -1,
        },
        # No auth header
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_health_endpoints(inventory_client, booking_client):
    for client in (inventory_client, booking_client):
        live = await client.get("/health/live")
        assert live.status_code == 200
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
