"""
Retry and circuit-breaker decorators for inter-service calls.

Usage:
    from shared.resilience.retry import with_retry, inventory_circuit

    @with_retry
    async def call_inventory():
        ...

    @inventory_circuit
    async def call_inventory():
        ...
"""
import functools
import logging
from typing import Any, Callable, TypeVar

from circuitbreaker import CircuitBreaker, CircuitBreakerError
from tenacity import (
    after_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

_log = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

# Retry: 3 attempts, exponential back-off 0.5 s → 4 s
with_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
    retry=retry_if_exception_type((Exception,)),
    after=after_log(_log, logging.WARNING),
    reraise=True,
)


class _InventoryCircuit(CircuitBreaker):
    """Open after 5 consecutive failures; retry after 30 s."""

    FAILURE_THRESHOLD = 5
    RECOVERY_TIMEOUT = 30
    EXPECTED_EXCEPTION = Exception


inventory_circuit = _InventoryCircuit()


def circuit_open_fallback(fallback_value: Any = None) -> Callable[[F], F]:
    """Decorator that returns fallback_value when the circuit is open."""

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await fn(*args, **kwargs)
            except CircuitBreakerError:
                _log.error(
                    "circuit_open",
                    extra={"function": fn.__name__},
                )
                return fallback_value

        return wrapper  # type: ignore[return-value]

    return decorator
