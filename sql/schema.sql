-- Database schema. Written in standard SQL so the same file works on both
-- SQLite and PostgreSQL. Statements are separated by semicolons.

-- Dimension table: one row per company.
CREATE TABLE IF NOT EXISTS stocks (
    ticker        VARCHAR(20)  PRIMARY KEY,
    company_name  VARCHAR(100) NOT NULL,
    sector        VARCHAR(50)  NOT NULL
);

-- Fact table: one row per company per trading day.
-- Metric columns are NULL until enough history exists to compute them.
CREATE TABLE IF NOT EXISTS daily_prices (
    ticker            VARCHAR(20)      NOT NULL REFERENCES stocks (ticker),
    date              DATE             NOT NULL,
    open              DOUBLE PRECISION NOT NULL,
    high              DOUBLE PRECISION NOT NULL,
    low               DOUBLE PRECISION NOT NULL,
    close             DOUBLE PRECISION NOT NULL,
    volume            BIGINT           NOT NULL,
    daily_return_pct  DOUBLE PRECISION,
    ma_7              DOUBLE PRECISION,
    ma_30             DOUBLE PRECISION,
    volatility_30     DOUBLE PRECISION,
    PRIMARY KEY (ticker, date)
);

-- The primary key already covers lookups by ticker.
-- This index speeds up "all stocks on one date" queries.
CREATE INDEX IF NOT EXISTS idx_daily_prices_date ON daily_prices (date);
