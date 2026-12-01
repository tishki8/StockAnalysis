"""Orchestration: run extract -> transform -> load.

Usage:
    python pipeline.py                  # backfill on first run, incremental after
    python pipeline.py --full-refresh   # re-download and overwrite stored history

Exit code is 0 on success and 1 on any failure, so a scheduler can detect
problems.
"""

import argparse
import logging
import sys
import time
from datetime import date, timedelta

import pandas as pd
from sqlalchemy.engine import Engine

import config
from extract import extract, latest_complete_date
from load import get_engine, get_first_dates, get_last_dates, get_recent_history, init_db, load
from transform import transform

logger = logging.getLogger("pipeline")


def setup_logging() -> None:
    """Send log messages to both the console and logs/pipeline.log."""
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(config.LOG_FILE, encoding="utf-8"),
        ],
        force=True,
    )
    # We log fetch problems ourselves, so silence yfinance's own messages.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)


def full_refresh_last_dates(engine: Engine) -> dict[str, date]:
    """Pretend each ticker was last loaded just before the refresh window.

    The window starts at the earliest stored date or one backfill period ago,
    whichever is older, so every stored row gets downloaded again.
    """
    backfill_start = latest_complete_date() - timedelta(days=config.BACKFILL_DAYS)
    return {
        ticker: min(first, backfill_start) - timedelta(days=1)
        for ticker, first in get_first_dates(engine).items()
    }


def run_pipeline(engine: Engine, full_refresh: bool = False) -> bool:
    """Run one ETL cycle. Returns True if every ticker succeeded."""
    init_db(engine)

    # Extract
    last_dates = full_refresh_last_dates(engine) if full_refresh else get_last_dates(engine)
    result = extract(config.TICKERS, last_dates)
    logger.info("Rows extracted: %d", result.rows)

    # Transform
    prices = pd.DataFrame()
    if result.raw_path is not None:
        raw = pd.read_csv(result.raw_path)
        # A full refresh recomputes from the downloaded data alone.
        history = None if full_refresh else get_recent_history(engine, config.TICKERS)
        prices = transform(raw, history)
    else:
        logger.info("No new data to transform")

    # Load (also keeps the stocks table in step with config.py)
    loaded = load(engine, prices)
    logger.info("Rows loaded: %d", loaded)

    if result.failed_tickers:
        logger.error("Failed tickers: %s", ", ".join(result.failed_tickers))
        return False
    return True


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="NIFTY 50 stock ETL pipeline")
    parser.add_argument(
        "--full-refresh", action="store_true",
        help="re-download all history, e.g. after a stock split or bonus issue",
    )
    args = parser.parse_args()

    setup_logging()
    started = time.perf_counter()
    logger.info("Pipeline started (full_refresh=%s)", args.full_refresh)
    try:
        succeeded = run_pipeline(get_engine(), args.full_refresh)
    except Exception:
        logger.exception("Pipeline failed")
        succeeded = False

    duration = time.perf_counter() - started
    status = "successfully" if succeeded else "with errors"
    logger.info("Pipeline finished %s in %.1fs", status, duration)
    return 0 if succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
