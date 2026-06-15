"""
Custom Prometheus metric definitions shared across services.

Usage:
    from shared.metrics.prometheus import (
        RESERVATION_CREATED,
        AVAILABILITY_DURATION,
        HOLD_ACTIVE,
        CACHE_HIT_RATIO,
    )

    RESERVATION_CREATED.labels(room_type="deluxe", channel="direct").inc()
"""
from prometheus_client import Counter, Gauge, Histogram

RESERVATION_CREATED = Counter(
    "reservation_created_total",
    "Total reservations created",
    ["room_type", "channel"],
)

RESERVATION_CANCELLED = Counter(
    "reservation_cancelled_total",
    "Total reservations cancelled",
    ["room_type"],
)

AVAILABILITY_DURATION = Histogram(
    "availability_check_duration_seconds",
    "Duration of availability check queries",
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5],
)

HOLD_ACTIVE = Gauge(
    "room_hold_active",
    "Current number of active room holds in Redis",
)

CACHE_HIT_RATIO = Gauge(
    "inventory_cache_hit_ratio",
    "Rolling ratio of Redis cache hits to total availability requests",
)

CIRCUIT_STATE = Gauge(
    "inventory_circuit_state",
    "Circuit breaker state: 0=closed, 1=open, 2=half-open",
)
