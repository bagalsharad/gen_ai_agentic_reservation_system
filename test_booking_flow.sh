#!/bin/bash
# End-to-end booking flow test
# Usage: ./test_booking_flow.sh

set -e

INVENTORY="http://localhost:8001"
BOOKING="http://localhost:8002"
PROPERTY_ID="a1b2c3d4-0000-0000-0000-000000000001"
RATE_PLAN_ID="b1b2c3d4-0000-0000-0000-000000000001"
GUEST_ID="c1b2c3d4-0000-0000-0000-000000000001"
CHECK_IN=$(date -v+7d +%Y-%m-%d 2>/dev/null || date -d "+7 days" +%Y-%m-%d)
CHECK_OUT=$(date -v+10d +%Y-%m-%d 2>/dev/null || date -d "+10 days" +%Y-%m-%d)

echo "============================================"
echo " Reservation System — End-to-End Test"
echo "============================================"
echo "Property : $PROPERTY_ID"
echo "Dates    : $CHECK_IN → $CHECK_OUT (3 nights)"
echo ""

# ── Step 1: Health checks ──────────────────────────────────────────────────
echo "── Step 1: Health Checks ──"
echo -n "Inventory service: "
curl -sf "$INVENTORY/health" | python3 -m json.tool
echo -n "Booking service:   "
curl -sf "$BOOKING/health" | python3 -m json.tool
echo ""

# ── Step 2: Check availability ─────────────────────────────────────────────
echo "── Step 2: Check Availability ──"
AVAIL=$(curl -sf "$INVENTORY/availability?property_id=$PROPERTY_ID&check_in=$CHECK_IN&check_out=$CHECK_OUT&adults=2")
echo "$AVAIL" | python3 -m json.tool
echo ""

# ── Step 3: Create reservation (no hold in direct API test) ───────────────
echo "── Step 3: Create Reservation ──"
RESERVATION=$(curl -sf -X POST "$BOOKING/reservations" \
  -H "Content-Type: application/json" \
  -d "{
    \"property_id\": \"$PROPERTY_ID\",
    \"room_type\": \"deluxe\",
    \"rate_plan_id\": \"$RATE_PLAN_ID\",
    \"guest_id\": \"$GUEST_ID\",
    \"check_in\": \"$CHECK_IN\",
    \"check_out\": \"$CHECK_OUT\",
    \"adults\": 2,
    \"children\": 0,
    \"channel\": \"direct\",
    \"special_requests\": \"High floor please\",
    \"hold_id\": \"test-hold-bypass\"
  }")
echo "$RESERVATION" | python3 -m json.tool
echo ""

RESERVATION_ID=$(echo "$RESERVATION" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
CONF_NUM=$(echo "$RESERVATION" | python3 -c "import sys,json; print(json.load(sys.stdin)['confirmation_number'])")

echo "✓ Reservation created: $CONF_NUM (ID: $RESERVATION_ID)"
echo ""

# ── Step 4: Fetch by confirmation number ──────────────────────────────────
echo "── Step 4: Fetch by Confirmation Number ──"
curl -sf "$BOOKING/reservations?confirmation_number=$CONF_NUM" | python3 -m json.tool
echo ""

# ── Step 5: Modify reservation ────────────────────────────────────────────
echo "── Step 5: Modify Special Request ──"
curl -sf -X PATCH "$BOOKING/reservations/$RESERVATION_ID" \
  -H "Content-Type: application/json" \
  -d '{"special_requests": "High floor, away from elevator, extra pillows"}' \
  | python3 -m json.tool
echo ""

# ── Step 6: Cancel reservation ────────────────────────────────────────────
echo "── Step 6: Cancel Reservation ──"
curl -sf -X DELETE "$BOOKING/reservations/$RESERVATION_ID" \
  -H "Content-Type: application/json" \
  -d '{"reason": "Change of plans", "cancelled_by": "guest"}' \
  | python3 -m json.tool
echo ""

echo "============================================"
echo " All steps completed successfully!"
echo "============================================"
