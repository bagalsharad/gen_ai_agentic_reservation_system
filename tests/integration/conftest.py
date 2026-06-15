"""
Pytest fixtures for integration tests.

Requires running PostgreSQL + Redis (provided by CI services or docker-compose).
Services are started in-process using lifespan, so no external HTTP servers needed.
"""
import asyncio
import os

import httpx
import pytest
import pytest_asyncio

# Point services at test infrastructure
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/reservations")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")
os.environ.setdefault("INVENTORY_SERVICE_URL", "http://localhost:8001")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-ci-only")
os.environ.setdefault("SERVICE_API_KEY", "test-api-key-for-ci")
os.environ.setdefault("AUTO_MIGRATE", "true")

# Import apps after env vars are set
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services.inventory_service.main import app as inventory_app  # type: ignore
from services.booking_service.main import app as booking_app      # type: ignore


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def inventory_client():
    async with httpx.AsyncClient(
        app=inventory_app, base_url="http://test-inventory"
    ) as client:
        yield client


@pytest_asyncio.fixture(scope="session")
async def booking_client():
    async with httpx.AsyncClient(
        app=booking_app, base_url="http://test-booking"
    ) as client:
        yield client


# Shared test constants
PROPERTY_ID = "a1b2c3d4-0000-0000-0000-000000000001"
RATE_PLAN_ID = "b1b2c3d4-0000-0000-0000-000000000001"
AUTH_HEADERS = {"X-API-Key": "test-api-key-for-ci"}
CHECK_IN = "2026-09-15"
CHECK_OUT = "2026-09-18"
