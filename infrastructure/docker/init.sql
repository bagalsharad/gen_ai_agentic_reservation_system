-- Initialize reservation system schema with seed data

-- ── Tables ──────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS properties (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        VARCHAR(200) NOT NULL,
    brand       VARCHAR(100),
    city        VARCHAR(100),
    country_code CHAR(2),
    currency_code CHAR(3) DEFAULT 'USD',
    created_at  TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rate_plans (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    property_id UUID NOT NULL,
    code        VARCHAR(20) NOT NULL,
    name        VARCHAR(100) NOT NULL,
    is_refundable BOOLEAN DEFAULT TRUE,
    cancellation_hours INT DEFAULT 24,
    created_at  TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS inventory (
    id              SERIAL PRIMARY KEY,
    property_id     UUID NOT NULL,
    room_type       VARCHAR(50) NOT NULL,
    date            DATE NOT NULL,
    total_rooms     INT DEFAULT 0,
    available_rooms INT DEFAULT 0,
    held_rooms      INT DEFAULT 0,
    occupied_rooms  INT DEFAULT 0,
    UNIQUE (property_id, room_type, date)
);

CREATE TABLE IF NOT EXISTS rate_rules (
    id              SERIAL PRIMARY KEY,
    property_id     UUID NOT NULL,
    room_type       VARCHAR(50) NOT NULL,
    rate_plan_id    UUID NOT NULL,
    rate_plan_name  VARCHAR(100),
    start_date      DATE NOT NULL,
    end_date        DATE NOT NULL,
    rate_per_night  NUMERIC(10,2) NOT NULL,
    channel         VARCHAR(50) DEFAULT 'direct'
);

CREATE TABLE IF NOT EXISTS reservations (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    confirmation_number  VARCHAR(30) UNIQUE NOT NULL,
    property_id          UUID NOT NULL,
    room_id              UUID,
    room_type            VARCHAR(50) NOT NULL,
    rate_plan_id         UUID NOT NULL,
    guest_id             UUID NOT NULL,
    check_in             VARCHAR(10) NOT NULL,
    check_out            VARCHAR(10) NOT NULL,
    adults               INT DEFAULT 1,
    children             INT DEFAULT 0,
    status               VARCHAR(20) DEFAULT 'confirmed',
    channel              VARCHAR(30) DEFAULT 'direct',
    rate_per_night       NUMERIC(10,2) NOT NULL,
    total_amount         NUMERIC(10,2) NOT NULL,
    currency_code        CHAR(3) DEFAULT 'USD',
    special_requests     VARCHAR(500),
    hold_id              VARCHAR(100),
    external_id          VARCHAR(100),
    created_at           TIMESTAMP DEFAULT NOW(),
    updated_at           TIMESTAMP DEFAULT NOW()
);

-- ── Seed Data ────────────────────────────────────────────────────────────────

-- Property: Marriott Times Square (demo)
INSERT INTO properties (id, name, brand, city, country_code)
VALUES (
    'a1b2c3d4-0000-0000-0000-000000000001',
    'Marriott Times Square',
    'Marriott Hotels',
    'New York',
    'US'
) ON CONFLICT DO NOTHING;

-- Rate Plans
INSERT INTO rate_plans (id, property_id, code, name, is_refundable, cancellation_hours)
VALUES
    ('b1b2c3d4-0000-0000-0000-000000000001',
     'a1b2c3d4-0000-0000-0000-000000000001',
     'BAR', 'Best Available Rate', TRUE, 24),
    ('b1b2c3d4-0000-0000-0000-000000000002',
     'a1b2c3d4-0000-0000-0000-000000000001',
     'MEMBER', 'Bonvoy Member Rate', TRUE, 48),
    ('b1b2c3d4-0000-0000-0000-000000000003',
     'a1b2c3d4-0000-0000-0000-000000000001',
     'AAA', 'AAA Discount Rate', TRUE, 24)
ON CONFLICT DO NOTHING;

-- Inventory: 90 days of availability from today
INSERT INTO inventory (property_id, room_type, date, total_rooms, available_rooms)
SELECT
    'a1b2c3d4-0000-0000-0000-000000000001',
    room_type,
    CURRENT_DATE + seq,
    total,
    total
FROM (VALUES
    ('standard',     50),
    ('deluxe',       30),
    ('suite',        15),
    ('junior_suite', 10),
    ('presidential',  2)
) AS rt(room_type, total),
generate_series(0, 89) AS seq
ON CONFLICT (property_id, room_type, date) DO NOTHING;

-- Rate Rules: BAR rates per room type
INSERT INTO rate_rules (property_id, room_type, rate_plan_id, rate_plan_name, start_date, end_date, rate_per_night, channel)
SELECT
    'a1b2c3d4-0000-0000-0000-000000000001',
    room_type,
    'b1b2c3d4-0000-0000-0000-000000000001',
    'Best Available Rate',
    CURRENT_DATE,
    CURRENT_DATE + INTERVAL '1 year',
    base_rate,
    'direct'
FROM (VALUES
    ('standard',      199.00),
    ('deluxe',        299.00),
    ('suite',         499.00),
    ('junior_suite',  699.00),
    ('presidential', 1499.00)
) AS rates(room_type, base_rate);

-- Bonvoy Member rates (10% discount)
INSERT INTO rate_rules (property_id, room_type, rate_plan_id, rate_plan_name, start_date, end_date, rate_per_night, channel)
SELECT
    'a1b2c3d4-0000-0000-0000-000000000001',
    room_type,
    'b1b2c3d4-0000-0000-0000-000000000002',
    'Bonvoy Member Rate',
    CURRENT_DATE,
    CURRENT_DATE + INTERVAL '1 year',
    ROUND(base_rate * 0.90, 2),
    'direct'
FROM (VALUES
    ('standard',      199.00),
    ('deluxe',        299.00),
    ('suite',         499.00),
    ('junior_suite',  699.00),
    ('presidential', 1499.00)
) AS rates(room_type, base_rate);
