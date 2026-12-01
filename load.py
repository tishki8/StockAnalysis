"""Load step: create tables, upsert rows and read data back.

All database code is in this module. The SQL used here runs unchanged on both
SQLite and PostgreSQL.
"""

import logging
from datetime import date
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url

import config
from transform import BASE_COLUMNS, OUTPUT_COLUMNS

logger = logging.getLogger(__name__)

# "Upsert": insert the row, or update it if the primary key already exists.
# This is what makes re-running the pipeline safe (idempotent).
UPSERT_STOCK_SQL = text("""
    INSERT INTO stocks (ticker, company_name, sector)
    VALUES (:ticker, :company_name, :sector)
    ON CONFLICT (ticker) DO UPDATE SET
        company_name = excluded.company_name,
        sector = excluded.sector
""")

UPSERT_PRICE_SQL = text("""
    INSERT INTO daily_prices (
        ticker, date, open, high, low, close, volume,
        daily_return_pct, ma_7, ma_30, volatility_30
    )
    VALUES (
        :ticker, :date, :open, :high, :low, :close, :volume,
        :daily_return_pct, :ma_7, :ma_30, :volatility_30
    )
    ON CONFLICT (ticker, date) DO UPDATE SET
        open = excluded.open,
        high = excluded.high,
        low = excluded.low,
        close = excluded.close,
        volume = excluded.volume,
        daily_return_pct = excluded.daily_return_pct,
        ma_7 = excluded.ma_7,
        ma_30 = excluded.ma_30,
        volatility_30 = excluded.volatility_30
""")


def get_engine(db_url: str = config.DB_URL) -> Engine:
    """Create a SQLAlchemy engine, making the SQLite folder if needed."""
    url = make_url(db_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url)


def init_db(engine: Engine, schema_path: Path = config.SCHEMA_PATH) -> None:
    """Create tables and indexes if they do not exist yet."""
    lines = schema_path.read_text(encoding="utf-8").splitlines()
    # Remove comment lines first, so a ";" inside a comment cannot split a statement.
    sql = "\n".join(line for line in lines if not line.strip().startswith("--"))
    with engine.begin() as conn:
        for statement in sql.split(";"):
            if statement.strip():
                conn.execute(text(statement))


def upsert_stocks(conn: Connection, stocks: dict[str, dict[str, str]]) -> None:
    """Insert or update company details."""
    records = [{"ticker": ticker, **details} for ticker, details in stocks.items()]
    conn.execute(UPSERT_STOCK_SQL, records)


def to_records(df: pd.DataFrame) -> list[dict]:
    """Convert a DataFrame to plain Python values the database driver accepts."""
    df = df[OUTPUT_COLUMNS].copy()
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    # Switch to generic objects so missing numbers can become None (SQL NULL).
    df = df.astype(object).where(df.notna(), None)
    return df.to_dict("records")


def upsert_prices(conn: Connection, df: pd.DataFrame) -> int:
    """Insert or update daily price rows. Returns the number of rows written."""
    if df.empty:
        return 0
    records = to_records(df)
    conn.execute(UPSERT_PRICE_SQL, records)
    return len(records)


def load(engine: Engine, prices: pd.DataFrame,
         stocks: dict[str, dict[str, str]] = config.STOCKS) -> int:
    """Write company details and prices in a single transaction.

    If anything fails, the whole load is rolled back.
    """
    with engine.begin() as conn:
        upsert_stocks(conn, stocks)  # first, because prices reference stocks
        count = upsert_prices(conn, prices)
    logger.info("Upserted %d price rows", count)
    return count


def _date_per_ticker(engine: Engine, aggregate: str) -> dict[str, date]:
    """Return MIN(date) or MAX(date) for each ticker."""
    # `aggregate` is only ever the literal "MIN" or "MAX" from the callers below.
    query = text(f"SELECT ticker, {aggregate}(date) AS d FROM daily_prices GROUP BY ticker")
    with engine.connect() as conn:
        rows = conn.execute(query).all()
    # SQLite returns text and PostgreSQL returns a date; normalise both.
    return {ticker: pd.Timestamp(value).date() for ticker, value in rows}


def get_last_dates(engine: Engine) -> dict[str, date]:
    """Latest stored date per ticker (drives the incremental load)."""
    return _date_per_ticker(engine, "MAX")


def get_first_dates(engine: Engine) -> dict[str, date]:
    """Earliest stored date per ticker (used by a full refresh)."""
    return _date_per_ticker(engine, "MIN")


def get_recent_history(engine: Engine, tickers: list[str],
                       rows_per_ticker: int = config.HISTORY_ROWS) -> pd.DataFrame:
    """Return the most recent stored rows for each ticker."""
    query = text(f"""
        SELECT {", ".join(BASE_COLUMNS)}
        FROM daily_prices
        WHERE ticker = :ticker
        ORDER BY date DESC
        LIMIT :limit
    """)
    with engine.connect() as conn:
        frames = [
            pd.read_sql(query, conn, params={"ticker": t, "limit": rows_per_ticker})
            for t in tickers
        ]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return pd.DataFrame(columns=BASE_COLUMNS)
    history = pd.concat(frames, ignore_index=True)
    history["date"] = pd.to_datetime(history["date"])
    return history
