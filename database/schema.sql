-- GlitchHunter Database Schema
-- Run: psql -U postgres -d glitchhunter -f schema.sql

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ── Canonical products (normalised) ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS products (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    canonical_name TEXT NOT NULL,
    brand         TEXT,
    model_number  TEXT,
    upc           TEXT,
    category      TEXT,
    msrp          NUMERIC(10, 2),
    created_at    TIMESTAMPTZ DEFAULT NOW(),
    updated_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_products_model ON products (model_number);
CREATE INDEX IF NOT EXISTS idx_products_upc   ON products (upc);

-- ── Raw listings from retailers ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS offers (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    product_id  UUID REFERENCES products (id) ON DELETE CASCADE,
    retailer    TEXT NOT NULL,           -- 'walmart' | 'bestbuy' | 'ebay'
    external_id TEXT,                    -- retailer's own product/item ID
    seller      TEXT,                    -- marketplace seller name if applicable
    condition   TEXT DEFAULT 'new',      -- 'new' | 'used' | 'refurbished'
    price       NUMERIC(10, 2) NOT NULL,
    in_stock    BOOLEAN DEFAULT TRUE,
    url         TEXT,
    raw_title   TEXT,
    scanned_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_offers_product  ON offers (product_id);
CREATE INDEX IF NOT EXISTS idx_offers_retailer ON offers (retailer);
CREATE INDEX IF NOT EXISTS idx_offers_scanned  ON offers (scanned_at DESC);

-- ── Price history (one row per offer snapshot) ────────────────────────────────
CREATE TABLE IF NOT EXISTS price_history (
    id          BIGSERIAL PRIMARY KEY,
    product_id  UUID REFERENCES products (id) ON DELETE CASCADE,
    retailer    TEXT NOT NULL,
    price       NUMERIC(10, 2) NOT NULL,
    condition   TEXT DEFAULT 'new',
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ph_product   ON price_history (product_id, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_ph_retailer  ON price_history (retailer, recorded_at DESC);

-- ── Detected anomalies / glitches ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS alerts (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    offer_id        UUID REFERENCES offers (id) ON DELETE CASCADE,
    product_id      UUID REFERENCES products (id) ON DELETE CASCADE,
    glitch_price    NUMERIC(10, 2) NOT NULL,
    normal_price    NUMERIC(10, 2),
    drop_pct        NUMERIC(5, 2),
    anomaly_score   NUMERIC(5, 2),
    status          TEXT DEFAULT 'live',   -- 'live' | 'expired' | 'honoured' | 'cancelled'
    notified_at     TIMESTAMPTZ,
    detected_at     TIMESTAMPTZ DEFAULT NOW(),
    resolved_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_alerts_status     ON alerts (status);
CREATE INDEX IF NOT EXISTS idx_alerts_detected   ON alerts (detected_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_score      ON alerts (anomaly_score DESC);

-- ── Helper: auto-update updated_at on products ───────────────────────────────
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_products_updated_at ON products;
CREATE TRIGGER trg_products_updated_at
    BEFORE UPDATE ON products
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
