"""Shared test data builders."""

from collections.abc import Callable

import pandas as pd
import pytest


@pytest.fixture
def make_raw() -> Callable[..., pd.DataFrame]:
    """Return a function that builds raw data shaped like the extract output."""
    def build(closes: list[float], ticker: str = "TCS.NS",
              start: str = "2026-01-01") -> pd.DataFrame:
        dates = pd.bdate_range(start, periods=len(closes))
        return pd.DataFrame({
            "Date": dates.strftime("%Y-%m-%d"),
            "Ticker": ticker,
            "Open": closes,
            "High": [c + 1 for c in closes],
            "Low": [c - 1 for c in closes],
            "Close": closes,
            "Volume": 1000,
        })

    return build
