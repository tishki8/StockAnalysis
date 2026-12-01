"""Transform step: clean raw data, check its quality and add metrics.

Every function takes a DataFrame and returns a new one (no database or network
access), which makes them easy to test.
"""

import logging
import re

import pandas as pd

import config

logger = logging.getLogger(__name__)

KEY_COLUMNS = ["ticker", "date"]
PRICE_COLUMNS = ["open", "high", "low", "close"]
BASE_COLUMNS = KEY_COLUMNS + PRICE_COLUMNS + ["volume"]
METRIC_COLUMNS = ["daily_return_pct", "ma_7", "ma_30", "volatility_30"]
OUTPUT_COLUMNS = BASE_COLUMNS + METRIC_COLUMNS


class DataQualityError(Exception):
    """Raised when data fails a quality check and must not be loaded."""


def to_snake_case(name: str) -> str:
    """Convert a column name such as 'Adj Close' or 'dailyReturn' to snake_case."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.strip())
    return re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()


def standardise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename all columns to snake_case."""
    return df.rename(columns=to_snake_case)


def enforce_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    """Give every column the correct type.

    Values that cannot be parsed become missing (NaN/NaT) and are dealt with by
    the missing-value step or caught by the quality checks.
    """
    df = df.copy()
    df["ticker"] = df["ticker"].astype("string").str.strip().str.upper()
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    for column in PRICE_COLUMNS + ["volume"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    return df


def drop_placeholder_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Remove fake rows that Yahoo sometimes returns for market holidays.

    They show zero volume and one repeated price (open = high = low = close).
    Keeping them would add false 0% returns and distort the averages.
    """
    no_trades = df["volume"] == 0
    flat_price = df[PRICE_COLUMNS].nunique(axis=1) == 1
    placeholder = no_trades & flat_price
    if placeholder.any():
        logger.info("Dropped %d zero-volume placeholder row(s)", placeholder.sum())
    return df[~placeholder]


def handle_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    """Deal with gaps in the data.

    Rules:
      * Rows without a ticker or date cannot be identified: drop them.
      * Rows with no prices at all are empty placeholders: drop them.
      * Missing open/high/low: use that day's close.
      * Missing volume: use 0.
      * Missing close is NOT filled. We never invent the most important number;
        the quality check fails the run instead.
    """
    df = df.dropna(subset=KEY_COLUMNS)
    df = df.dropna(subset=PRICE_COLUMNS, how="all").copy()
    for column in ["open", "high", "low"]:
        df[column] = df[column].fillna(df["close"])
    df["volume"] = df["volume"].fillna(0).round().astype("int64")
    return df


def drop_duplicate_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per (ticker, date). The last occurrence wins."""
    return df.drop_duplicates(subset=KEY_COLUMNS, keep="last")


def clean(raw: pd.DataFrame) -> pd.DataFrame:
    """Run all cleaning steps and return rows sorted by ticker and date."""
    df = standardise_columns(raw)
    missing = set(BASE_COLUMNS) - set(df.columns)
    if missing:
        raise DataQualityError(f"Raw data is missing columns: {sorted(missing)}")
    df = enforce_dtypes(df[BASE_COLUMNS])
    # Must run before missing values are filled, so that only rows Yahoo itself
    # reported as flat with zero volume are removed.
    df = drop_placeholder_rows(df)
    df = handle_missing_values(df)
    df = drop_duplicate_rows(df)
    return df.sort_values(KEY_COLUMNS).reset_index(drop=True)


def run_quality_checks(df: pd.DataFrame) -> None:
    """Stop the pipeline if the data is unsafe to load.

    All checks run before raising, so one error message lists every problem.

    Raises:
        DataQualityError: If any check fails.
    """
    checks = {
        "null close": df["close"].isna(),
        "negative price": (df[PRICE_COLUMNS] < 0).any(axis=1),
        "negative volume": df["volume"] < 0,
        "duplicate (ticker, date)": df.duplicated(subset=KEY_COLUMNS, keep=False),
    }
    failures = []
    for name, bad_rows in checks.items():
        count = int(bad_rows.sum())
        if count:
            examples = df.loc[bad_rows, KEY_COLUMNS].head(3).to_dict("records")
            failures.append(f"{name}: {count} row(s), e.g. {examples}")

    if failures:
        message = "Data quality checks failed -> " + "; ".join(failures)
        logger.error(message)
        raise DataQualityError(message)
    logger.info("Data quality checks passed for %d rows", len(df))


def add_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Add daily return, moving averages and rolling volatility per ticker.

    * daily_return_pct: % change in close from the previous trading day.
    * ma_7 / ma_30: average close over the last 7 / 30 trading days.
    * volatility_30: standard deviation of the last 30 daily returns
      (in percentage points, not annualised).

    A metric stays empty until its window is full.
    """
    df = df.sort_values(KEY_COLUMNS).reset_index(drop=True)
    # groupby keeps each stock's calculations separate from the others.
    close = df.groupby("ticker")["close"]
    df["daily_return_pct"] = close.pct_change() * 100
    df["ma_7"] = close.transform(lambda s: s.rolling(config.SHORT_MA_WINDOW).mean())
    df["ma_30"] = close.transform(lambda s: s.rolling(config.LONG_MA_WINDOW).mean())
    df["volatility_30"] = df.groupby("ticker")["daily_return_pct"].transform(
        lambda s: s.rolling(config.VOLATILITY_WINDOW).std()
    )
    return df


def transform(raw: pd.DataFrame, history: pd.DataFrame | None = None) -> pd.DataFrame:
    """Turn raw rows into rows that are ready to load.

    Args:
        raw: Newly extracted data.
        history: Recent rows already in the database. A new day's 30-day average
            depends on the previous days, so incremental loads need them.

    Returns:
        Only the new rows, with metrics. History rows are used for the
        calculations but not returned.
    """
    new_rows = clean(raw)
    if new_rows.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    run_quality_checks(new_rows)

    combined = new_rows
    if history is not None and not history.empty:
        old_rows = enforce_dtypes(history[BASE_COLUMNS])
        # New data comes last, so it replaces history for the same day.
        combined = drop_duplicate_rows(pd.concat([old_rows, new_rows], ignore_index=True))

    with_metrics = add_metrics(combined)
    new_keys = pd.MultiIndex.from_frame(new_rows[KEY_COLUMNS])
    is_new = pd.MultiIndex.from_frame(with_metrics[KEY_COLUMNS]).isin(new_keys)
    return with_metrics.loc[is_new, OUTPUT_COLUMNS].reset_index(drop=True)
