/**
 * k6 load test: ramp from 1 → 100 concurrent bookings over 5 min.
 * Pass criteria: p95 < 500 ms, error rate < 1 %.
 *
 * Run: k6 run tests/load/booking_ramp.js \
 *        -e BOOKING_URL=http://localhost:8002 \
 *        -e API_KEY=your-service-api-key
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Rate } from "k6/metrics";
import { uuidv4 } from "https://jslib.k6.io/k6-utils/1.4.0/index.js";

const errorRate = new Rate("errors");

export const options = {
  scenarios: {
    ramp: {
      executor: "ramping-vus",
      startVUs: 1,
      stages: [
        { duration: "1m", target: 25 },
        { duration: "2m", target: 100 },
        { duration: "1m", target: 100 },
        { duration: "1m", target: 0 },
      ],
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<500"],
    errors: ["rate<0.01"],
  },
};

const BASE = __ENV.BOOKING_URL || "http://localhost:8002";
const API_KEY = __ENV.API_KEY || "dev-service-key";
const PROPERTY_ID = "a1b2c3d4-0000-0000-0000-000000000001";
const RATE_PLAN_ID = "b1b2c3d4-0000-0000-0000-000000000001";

const HEADERS = {
  "Content-Type": "application/json",
  "X-API-Key": API_KEY,
};

export default function () {
  const payload = JSON.stringify({
    property_id: PROPERTY_ID,
    room_type: "deluxe",
    rate_plan_id: RATE_PLAN_ID,
    guest_id: uuidv4(),
    check_in: "2026-11-01",
    check_out: "2026-11-03",
    adults: 2,
    children: 0,
    channel: "direct",
    special_requests: "Load test booking",
    hold_id: `load-${uuidv4()}`,
    rate_per_night: 299.0,
  });

  const res = http.post(`${BASE}/reservations`, payload, { headers: HEADERS });

  const ok = check(res, {
    "created 201": (r) => r.status === 201,
    "has confirmation": (r) => {
      try {
        return JSON.parse(r.body).confirmation_number.startsWith("MRS-");
      } catch {
        return false;
      }
    },
  });

  errorRate.add(!ok);
  sleep(1);
}
