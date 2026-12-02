-- ============================================================================
-- 01_schema.sql
-- Scalable PostgreSQL Schema for IDX Quant Market Data ETL
-- ============================================================================

-- 1. Master Tickers (Dimension)
CREATE TABLE IF NOT EXISTS dim_tickers (
    ticker          VARCHAR(20) PRIMARY KEY,
    company_name    VARCHAR(150),
    sector          VARCHAR(100),
    is_benchmark    BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 2. Stock Universes / Groups (LQ45, IDX80, Custom Watchlists)
CREATE TABLE IF NOT EXISTS dim_universes (
    universe_id     SERIAL PRIMARY KEY,
    universe_name   VARCHAR(50) UNIQUE NOT NULL,
    description     TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 3. Many-to-Many Ticker-to-Universe Mapping
CREATE TABLE IF NOT EXISTS map_ticker_universe (
    ticker          VARCHAR(20) REFERENCES dim_tickers(ticker) ON DELETE CASCADE,
    universe_id     INT REFERENCES dim_universes(universe_id) ON DELETE CASCADE,
    is_active       BOOLEAN DEFAULT TRUE,
    added_at        TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (ticker, universe_id)
);

-- 4. Daily Time-Series OHLCV (Fact)
CREATE TABLE IF NOT EXISTS fact_daily_ohlcv (
    ticker          VARCHAR(20) NOT NULL REFERENCES dim_tickers(ticker),
    trade_date      DATE NOT NULL,
    open            NUMERIC(12, 2),
    high            NUMERIC(12, 2),
    low             NUMERIC(12, 2),
    close           NUMERIC(12, 2) NOT NULL,
    adj_close       NUMERIC(12, 2),
    volume          BIGINT,
    is_imputed      BOOLEAN DEFAULT FALSE,
    has_anomaly     BOOLEAN DEFAULT FALSE,
    ingested_at     TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (ticker, trade_date)
);

-- Time-Series Index for fast date-range queries
CREATE INDEX IF NOT EXISTS idx_ohlcv_date_ticker
    ON fact_daily_ohlcv (trade_date DESC, ticker);

-- 5. Fundamental Snapshots (Fact)
CREATE TABLE IF NOT EXISTS fact_fundamentals (
    ticker              VARCHAR(20) NOT NULL REFERENCES dim_tickers(ticker),
    as_of_date          DATE NOT NULL,
    market_cap          BIGINT,
    trailing_pe         NUMERIC(12, 4),
    price_to_book       NUMERIC(12, 4),
    return_on_equity    NUMERIC(10, 4),
    debt_to_equity      NUMERIC(12, 4),
    dividend_yield      NUMERIC(10, 4),
    ingested_at         TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (ticker, as_of_date)
);

-- 6. Pipeline Execution Audit Logs (Observability)
CREATE TABLE IF NOT EXISTS etl_audit_logs (
    run_id                  SERIAL PRIMARY KEY,
    run_timestamp           TIMESTAMPTZ DEFAULT NOW(),
    run_mode                VARCHAR(20) NOT NULL,
    universe_scope          VARCHAR(100),
    tickers_expected        INT NOT NULL,
    tickers_loaded          INT NOT NULL,
    rows_upserted           INT DEFAULT 0,
    missing_values_imputed  INT DEFAULT 0,
    anomalies_detected      INT DEFAULT 0,
    sanity_check_passed     BOOLEAN DEFAULT TRUE,
    execution_time_sec      NUMERIC(8, 2),
    status                  VARCHAR(30) NOT NULL,
    error_summary           TEXT
);