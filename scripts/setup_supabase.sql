-- Kalshi Trader — Supabase Schema
-- Run this via init_db.py (direct PostgreSQL connection)

BEGIN;

-- Drop existing tables (fresh start for dev)
DROP TABLE IF EXISTS daily_summary CASCADE;
DROP TABLE IF EXISTS trades CASCADE;
DROP TABLE IF EXISTS market_snapshots CASCADE;
DROP TABLE IF EXISTS strategies CASCADE;

-- Strategies table
CREATE TABLE strategies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    description TEXT,
    market_type TEXT,  -- weather, sports, politics, economy, crypto
    parameters JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    status TEXT DEFAULT 'active',  -- active, paused, killed
    total_pnl NUMERIC(12, 4) DEFAULT 0,
    win_rate NUMERIC(5, 4) DEFAULT 0,
    total_trades INT DEFAULT 0,
    rolling_pnl NUMERIC(12, 4) DEFAULT 0,
    rolling_trades INT DEFAULT 0
);

-- Trades table
CREATE TABLE trades (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    strategy_id UUID REFERENCES strategies(id) ON DELETE SET NULL,
    market_id TEXT NOT NULL,
    market_question TEXT,
    side TEXT NOT NULL,  -- yes / no
    entry_price NUMERIC(8, 4) NOT NULL,
    settlement_price NUMERIC(8, 4),
    quantity NUMERIC(10, 4) NOT NULL,
    entry_value NUMERIC(12, 4) NOT NULL,
    realized_pnl NUMERIC(12, 4),
    status TEXT DEFAULT 'open',  -- open, closed, cancelled
    opened_at TIMESTAMPTZ DEFAULT NOW(),
    closed_at TIMESTAMPTZ,
    hold_minutes NUMERIC(8, 2)
);

CREATE INDEX idx_trades_strategy ON trades(strategy_id);
CREATE INDEX idx_trades_market ON trades(market_id);
CREATE INDEX idx_trades_status ON trades(status);
CREATE INDEX idx_trades_opened ON trades(opened_at DESC);

-- Market snapshots (for historical price tracking)
CREATE TABLE market_snapshots (
    id BIGSERIAL PRIMARY KEY,
    market_id TEXT NOT NULL,
    market_question TEXT,
    yes_bid NUMERIC(8, 4),
    yes_ask NUMERIC(8, 4),
    volume NUMERIC(14, 2),
    liquidity NUMERIC(14, 2),
    last_close NUMERIC(8, 4),
    snapshot_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_snapshots_market ON market_snapshots(market_id);
CREATE INDEX idx_snapshots_time ON market_snapshots(snapshot_at DESC);

-- Daily summary per strategy
CREATE TABLE daily_summary (
    id BIGSERIAL PRIMARY KEY,
    date DATE NOT NULL,
    strategy_id UUID REFERENCES strategies(id) ON DELETE CASCADE,
    total_trades INT DEFAULT 0,
    gross_pnl NUMERIC(12, 4) DEFAULT 0,
    net_pnl NUMERIC(12, 4) DEFAULT 0,
    win_count INT DEFAULT 0,
    loss_count INT DEFAULT 0,
    avg_hold_minutes NUMERIC(8, 2),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(date, strategy_id)
);

-- Insert default strategies
INSERT INTO strategies (name, description, market_type, parameters, status) VALUES
  ('weather_momentum', 'NWS forecast changes → Kalshi price lag exploitation', 'weather',
   '{"forecast_shift_threshold": 0.15, "max_hold_minutes": 120, "entry_size_pct": 0.1}', 'active'),
  ('sports_momentum', 'ESPN live score changes → Kalshi market delayed reaction', 'sports',
   '{"score_change_threshold": 3, "max_hold_minutes": 30, "entry_size_pct": 0.1}', 'active'),
  ('odds_arb', 'Cross-venue odds discrepancy vs Kalshi YES price', 'economy',
   '{"min_edge_pct": 0.05, "max_hold_minutes": 60, "entry_size_pct": 0.1}', 'active'),
  ('polymarket_arb', 'Polymarket vs Kalshi price divergence', 'economy',
   '{"min_divergence": 0.03, "max_hold_minutes": 120, "entry_size_pct": 0.1}', 'active');

COMMIT;