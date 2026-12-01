"""Central configuration for the pipeline.

Every setting that might change (tickers, database, folders, window sizes)
lives here, so no other module needs a hardcoded path or magic number.
"""

import os
import tempfile
from datetime import time
from pathlib import Path

# --- Paths -------------------------------------------------------------------
# Built from this file's location, so the pipeline works from any working
# directory (important when cron or Task Scheduler starts it).
BASE_DIR = Path(__file__).resolve().parent
# Vercel sets the VERCEL variable. Its project folder is read-only, so generated
# files go to the temporary folder there.
IS_VERCEL = bool(os.getenv("VERCEL"))
OUTPUT_DIR = Path(tempfile.gettempdir()) / "stock-etl" if IS_VERCEL else BASE_DIR
DATA_DIR = OUTPUT_DIR / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
LOG_DIR = OUTPUT_DIR / "logs"
LOG_FILE = LOG_DIR / "pipeline.log"
SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"

# --- Database ----------------------------------------------------------------
# SQLite by default. Set the DATABASE_URL environment variable to use
# PostgreSQL, e.g. postgresql+psycopg2://user:password@localhost:5432/stocks
DEFAULT_DB_URL = f"sqlite:///{(DATA_DIR / 'stocks.db').as_posix()}"
DB_URL = os.getenv("DATABASE_URL") or DEFAULT_DB_URL

# --- Stocks to track ---------------------------------------------------------
# Company details are kept here because they rarely change, and this avoids an
# extra (and often unreliable) API call per ticker.
STOCKS: dict[str, dict[str, str]] = {
    "RELIANCE.NS": {"company_name": "Reliance Industries", "sector": "Energy"},
    "TCS.NS": {"company_name": "Tata Consultancy Services", "sector": "Information Technology"},
    "INFY.NS": {"company_name": "Infosys", "sector": "Information Technology"},
    "HDFCBANK.NS": {"company_name": "HDFC Bank", "sector": "Financial Services"},
    "ICICIBANK.NS": {"company_name": "ICICI Bank", "sector": "Financial Services"},
    "ITC.NS": {"company_name": "ITC", "sector": "Consumer Goods"},
    "SBIN.NS": {"company_name": "State Bank of India", "sector": "Financial Services"},
    "LT.NS": {"company_name": "Larsen & Toubro", "sector": "Construction"},
    "BHARTIARTL.NS": {"company_name": "Bharti Airtel", "sector": "Telecommunication"},
    "HINDUNILVR.NS": {"company_name": "Hindustan Unilever", "sector": "Consumer Goods"},
}
TICKERS: list[str] = list(STOCKS)

# --- Extract settings --------------------------------------------------------
BACKFILL_DAYS = 365          # calendar days fetched on the first run
MAX_RETRIES = 3              # attempts per ticker before giving up
RETRY_DELAY_SECONDS = 2.0    # wait before the first retry; doubles each time
# An empty response is normal for a short window (market holidays). For a window
# longer than this many days it is treated as a failure.
MAX_EMPTY_WINDOW_DAYS = 7

# Today's price bar is only final after the exchange closes (15:30 IST).
# Before this cut-off the pipeline ignores today, so half-day data is never saved.
MARKET_TIMEZONE = "Asia/Kolkata"
MARKET_DATA_READY_TIME = time(16, 0)

# --- Transform settings ------------------------------------------------------
# Windows are counted in trading days (rows), not calendar days.
SHORT_MA_WINDOW = 7
LONG_MA_WINDOW = 30
VOLATILITY_WINDOW = 30
# Past rows needed to compute metrics for a new row: 30 daily returns need
# 31 closing prices, i.e. 30 stored rows plus the new one.
HISTORY_ROWS = max(LONG_MA_WINDOW, VOLATILITY_WINDOW)

# --- Dashboard settings ------------------------------------------------------
TOP_MOVERS_COUNT = 5
LATEST_ROWS_SHOWN = 15
DASHBOARD_CACHE_SECONDS = 300
HOSTED_REFRESH_SECONDS = 3600   # how often the deployed app checks for new data
