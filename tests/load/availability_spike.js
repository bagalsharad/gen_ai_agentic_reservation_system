/**
 * k6 load test: 500 concurrent users hitting GET /availability for 60 s.
 * Pass criteria: p95 < 500 ms, error rate < 1 %.
 *
 * Run: k6 run tests/load/availability_spike.js \
 *        -e INVENTORY_URL=http://localhost:8001
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";

const errorRate = new Rate("errors");
const availDuration = new Trend("availability_duration", true);

export const options = {
  scenarios: {
    spike: {
      executor: "constant-vus",
      vus: 500,
      duration: "60s",
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<500"],
    errors: ["rate<0.01"],
  },
};

const BASE = __ENV.INVENTORY_URL || "http://localhost:8001";
const PROPERTY_ID = "a1b2c3d4-0000-0000-0000-000000000001";

export default function () {
  const url =
    `${BASE}/availability` +
    `?property_id=${PROPERTY_ID}` +
    `&check_in=2026-09-15` +
    `&check_out=2026-09-18` +
    `&adults=2`;

  const res = http.get(url);

  const ok = check(res, {
    "status 200": (r) => r.status === 200,
    "has slots": (r) => {
      try {
        return JSON.parse(r.body).length > 0;
      } catch {
        return false;
      }
    },
  });

  errorRate.add(!ok);
  availDuration.add(res.timings.duration);

  sleep(0.1);
}
