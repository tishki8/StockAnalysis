"""Extract step: download daily OHLCV data from Yahoo Finance into a raw CSV."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFPricesMissingError

import config

logger = logging.getLogger(__name__)

# By default yfinance swallows errors and returns an empty table. Turning that
# off lets us see failures, so we can retry them.
yf.config.debug.hide_exceptions = False
if config.IS_VERCEL:
    # yfinance caches to the home folder, which is not writable on Vercel.
    yf.set_tz_cache_location(str(config.DATA_DIR / "yfinance_cache"))

RAW_COLUMNS = ["Date", "Ticker", "Open", "High", "Low", "Close", "Volume"]

T = TypeVar("T")


@dataclass
class ExtractResult:
    """What happened during one extract run."""

    raw_path: Path | None       # None when there was nothing new to save
    rows: int
    failed_tickers: list[str]


def latest_complete_date(now: datetime | None = None) -> date:
    """Return the most recent date whose end-of-day data should be final.

    Args:
        now: Timezone-aware current time. Defaults to the actual time.
    """
    market_tz = ZoneInfo(config.MARKET_TIMEZONE)
    now = (now or datetime.now(market_tz)).astimezone(market_tz)
    if now.time() >= config.MARKET_DATA_READY_TIME:
        return now.date()
    return now.date() - timedelta(days=1)


def get_start_date(last_stored: date | None, end: date) -> date:
    """Return the first date to fetch for a ticker.

    A ticker with no stored data is backfilled. Otherwise we continue from the
    day after the last stored date (incremental load).
    """
    if last_stored is None:
        return end - timedelta(days=config.BACKFILL_DAYS)
    return last_stored + timedelta(days=1)


def has_weekday(start: date, end: date) -> bool:
    """Return True if at least one Monday-Friday falls in [start, end]."""
    if start > end:
        return False
    return bool(np.busday_count(start, end + timedelta(days=1)) > 0)


def with_retry(
    func: Callable[[], T],
    description: str,
    retries: int = config.MAX_RETRIES,
    delay: float = config.RETRY_DELAY_SECONDS,
) -> T:
    """Call `func`, retrying with exponential backoff if it raises.

    Args:
        func: Zero-argument function to call.
        description: Short text used in log messages.
        retries: Total number of attempts.
        delay: Seconds to wait after the first failure; doubles each time.

    Raises:
        Exception: Whatever `func` raised on the final attempt.
    """
    for attempt in range(1, retries + 1):
        try:
            return func()
        except Exception as error:
            if attempt == retries:
                raise
            wait = delay * 2 ** (attempt - 1)
            logger.warning(
                "%s failed (attempt %d/%d): %s. Retrying in %.0fs",
                description, attempt, retries, error, wait,
            )
            time.sleep(wait)
    raise ValueError("retries must be at least 1")


def download_history(ticker: str, start: date, end: date) -> pd.DataFrame:
    """Download daily prices for one ticker between start and end (inclusive).

    auto_adjust=False keeps the traded closing price, instead of rewriting past
    prices every time a dividend is paid.
    """
    history = yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),  # Yahoo's end is exclusive
        interval="1d",
        auto_adjust=False,
    )
    return to_raw_format(history, ticker)


def to_raw_format(history: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Turn yfinance output (date index) into flat rows with a Ticker column."""
    if history.empty:
        return pd.DataFrame(columns=RAW_COLUMNS)
    raw = history.copy()
    # The index is a timezone-aware timestamp; we only need the trading date.
    raw["Date"] = raw.index.strftime("%Y-%m-%d")
    raw["Ticker"] = ticker
    return raw[RAW_COLUMNS].reset_index(drop=True)


def fetch_ticker(ticker: str, start: date, end: date) -> pd.DataFrame:
    """Fetch one ticker with retries.

    "No prices found" is normal for a short window (e.g. a market holiday). For
    a long window, such as the first backfill, it means something is wrong.
    """
    allow_empty = (end - start).days < config.MAX_EMPTY_WINDOW_DAYS

    def attempt() -> pd.DataFrame:
        try:
            data = download_history(ticker, start, end)
        except YFPricesMissingError:
            if not allow_empty:
                raise
            return pd.DataFrame(columns=RAW_COLUMNS)
        if data.empty and not allow_empty:
            raise RuntimeError(f"no rows returned between {start} and {end}")
        return data

    return with_retry(attempt, f"Fetching {ticker}")


def save_raw_csv(data: pd.DataFrame, directory: Path = config.RAW_DATA_DIR) -> Path:
    """Save raw rows to a CSV named after the run date and time."""
    directory.mkdir(parents=True, exist_ok=True)
    # The time part stops a second run on the same day overwriting the first.
    path = directory / f"stock_prices_{datetime.now():%Y-%m-%d_%H%M%S}.csv"
    data.to_csv(path, index=False)
    return path


def extract(tickers: list[str], last_dates: dict[str, date]) -> ExtractResult:
    """Fetch new data for every ticker and save it as one raw CSV.

    A failure for one ticker is logged and recorded, but does not stop the
    others.

    Args:
        tickers: Symbols to fetch, e.g. "TCS.NS".
        last_dates: Last stored date per ticker. Missing tickers are backfilled.
    """
    end = latest_complete_date()
    frames: list[pd.DataFrame] = []
    failed: list[str] = []

    for ticker in tickers:
        last_stored = last_dates.get(ticker)
        start = get_start_date(last_stored, end)
        if not has_weekday(start, end):
            logger.info("%s is already up to date (last stored: %s)", ticker, last_stored)
            continue
        try:
            data = fetch_ticker(ticker, start, end)
        except Exception:
            logger.exception("Giving up on %s after %d attempts", ticker, config.MAX_RETRIES)
            failed.append(ticker)
            continue
        logger.info("%s: fetched %d rows (%s to %s)", ticker, len(data), start, end)
        if not data.empty:
            frames.append(data)

    if not frames:
        return ExtractResult(raw_path=None, rows=0, failed_tickers=failed)

    combined = pd.concat(frames, ignore_index=True)
    path = save_raw_csv(combined)
    logger.info("Saved raw data to %s", path)
    return ExtractResult(raw_path=path, rows=len(combined), failed_tickers=failed)
