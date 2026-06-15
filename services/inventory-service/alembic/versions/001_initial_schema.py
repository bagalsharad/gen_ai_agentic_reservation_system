"""Initial schema with all tables and composite indexes.

Revision ID: 001
Revises:
Create Date: 2026-06-01
"""
from alembic import op

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS properties (
            id          UUID PRIMARY KEY,
            name        VARCHAR(200) NOT NULL,
            address     TEXT,
            city        VARCHAR(100),
            country     VARCHAR(100),
            timezone    VARCHAR(50) DEFAULT 'UTC',
            created_at  TIMESTAMPTZ DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS rate_plans (
            id          UUID PRIMARY KEY,
            property_id UUID NOT NULL REFERENCES properties(id),
            name        VARCHAR(100) NOT NULL,
            code        VARCHAR(20) NOT NULL,
            description TEXT,
            is_active   BOOLEAN DEFAULT TRUE,
            created_at  TIMESTAMPTZ DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            id               SERIAL PRIMARY KEY,
            property_id      UUID NOT NULL,
            room_type        VARCHAR(50) NOT NULL,
            date             DATE NOT NULL,
            total_rooms      INTEGER DEFAULT 0,
            available_rooms  INTEGER DEFAULT 0,
            held_rooms       INTEGER DEFAULT 0,
            occupied_rooms   INTEGER DEFAULT 0,
            CONSTRAINT uq_inventory_property_room_date UNIQUE (property_id, room_type, date)
        )
    """)
    # Composite index for availability queries — eliminates sequential scans
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_inventory_property_room_date
        ON inventory (property_id, room_type, date)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS rate_rules (
            id             SERIAL PRIMARY KEY,
            property_id    UUID NOT NULL,
            room_type      VARCHAR(50) NOT NULL,
            rate_plan_id   UUID NOT NULL,
            rate_plan_name VARCHAR(100),
            start_date     DATE NOT NULL,
            end_date       DATE NOT NULL,
            rate_per_night NUMERIC(10,2) NOT NULL,
            channel        VARCHAR(50) DEFAULT 'direct'
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_rate_rules_lookup
        ON rate_rules (property_id, room_type, channel, start_date, end_date)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS reservations (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            confirmation_number VARCHAR(30) UNIQUE NOT NULL,
            property_id         UUID NOT NULL,
            room_id             UUID,
            room_type           VARCHAR(50) NOT NULL,
            rate_plan_id        UUID NOT NULL,
            guest_id            UUID NOT NULL,
            check_in            VARCHAR(10) NOT NULL,
            check_out           VARCHAR(10) NOT NULL,
            adults              INTEGER DEFAULT 1,
            children            INTEGER DEFAULT 0,
            status              VARCHAR(20) DEFAULT 'confirmed',
            channel             VARCHAR(30) DEFAULT 'direct',
            rate_per_night      NUMERIC(10,2) NOT NULL,
            total_amount        NUMERIC(10,2) NOT NULL,
            currency_code       VARCHAR(3) DEFAULT 'USD',
            special_requests    VARCHAR(500) DEFAULT '',
            hold_id             VARCHAR(100),
            external_id         VARCHAR(100),
            created_at          TIMESTAMPTZ DEFAULT NOW(),
            updated_at          TIMESTAMPTZ DEFAULT NOW()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_reservations_guest
        ON reservations (guest_id, status, created_at DESC)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_reservations_property_status
        ON reservations (property_id, status)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_reservations_conf
        ON reservations (confirmation_number)
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS reservations CASCADE")
    op.execute("DROP TABLE IF EXISTS rate_rules CASCADE")
    op.execute("DROP TABLE IF EXISTS inventory CASCADE")
    op.execute("DROP TABLE IF EXISTS rate_plans CASCADE")
    op.execute("DROP TABLE IF EXISTS properties CASCADE")
