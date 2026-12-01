"""Tests for cleaning and metric calculations."""

import numpy as np
import pandas as pd
import pytest

from transform import (
    METRIC_COLUMNS, OUTPUT_COLUMNS, add_metrics, clean, to_snake_case, transform,
)


@pytest.mark.parametrize("original, expected", [
    ("Close", "close"),
    ("Adj Close", "adj_close"),
    ("dailyReturn", "daily_return"),
    ("  Stock-Splits ", "stock_splits"),
    ("ticker", "ticker"),
])
def test_to_snake_case(original, expected):
    assert to_snake_case(original) == expected


def test_clean_sets_names_and_dtypes(make_raw):
    raw = make_raw([100.0, 101.0]).astype(str)  # everything arrives as text
    df = clean(raw)

    assert list(df.columns) == ["ticker", "date", "open", "high", "low", "close", "volume"]
    assert pd.api.types.is_datetime64_any_dtype(df["date"])
    assert pd.api.types.is_float_dtype(df["close"])
    assert pd.api.types.is_integer_dtype(df["volume"])


def test_clean_drops_duplicates_keeping_last(make_raw):
    raw = make_raw([100.0, 101.0])
    corrected = raw.iloc[[1]].assign(Close=999.0)
    df = clean(pd.concat([raw, corrected]))

    assert len(df) == 2
    assert df["close"].tolist() == [100.0, 999.0]


def test_clean_drops_rows_without_any_price(make_raw):
    raw = make_raw([100.0, 101.0, 102.0])
    raw.loc[1, ["Open", "High", "Low", "Close"]] = np.nan

    assert clean(raw)["close"].tolist() == [100.0, 102.0]


def test_clean_drops_holiday_placeholder_rows(make_raw):
    raw = make_raw([100.0, 101.0, 102.0])
    raw.loc[1, ["Open", "High", "Low", "Close", "Volume"]] = [100, 100, 100, 100, 0]

    assert clean(raw)["close"].tolist() == [100.0, 102.0]


def test_zero_volume_row_with_price_movement_is_kept(make_raw):
    raw = make_raw([100.0]).assign(Volume=0)  # high and low differ from close

    assert len(clean(raw)) == 1


def test_batch_with_only_placeholders_returns_nothing(make_raw):
    raw = make_raw([100.0]).assign(Open=100.0, High=100.0, Low=100.0, Volume=0)
    result = transform(raw)

    assert result.empty
    assert list(result.columns) == OUTPUT_COLUMNS


def test_clean_fills_missing_open_and_volume(make_raw):
    raw = make_raw([100.0])
    raw.loc[0, ["Open", "Volume"]] = np.nan
    row = clean(raw).iloc[0]

    assert row["open"] == 100.0
    assert row["volume"] == 0


def test_clean_does_not_fill_missing_close(make_raw):
    raw = make_raw([100.0, 101.0])
    raw.loc[1, "Close"] = np.nan

    assert clean(raw)["close"].isna().sum() == 1


def test_daily_return(make_raw):
    df = add_metrics(clean(make_raw([100.0, 110.0, 99.0])))

    assert np.isnan(df["daily_return_pct"][0])
    assert df["daily_return_pct"][1:].tolist() == pytest.approx([10.0, -10.0])


def test_moving_averages_wait_for_a_full_window(make_raw):
    closes = [float(v) for v in range(1, 41)]
    df = add_metrics(clean(make_raw(closes)))

    assert df["ma_7"][:6].isna().all()
    assert df["ma_7"][6] == pytest.approx(4.0)       # mean of 1..7
    assert df["ma_30"][:29].isna().all()
    assert df["ma_30"][29] == pytest.approx(15.5)    # mean of 1..30


def test_volatility_is_std_of_last_30_returns(make_raw):
    closes = [100.0 + (i % 5) * 2 for i in range(40)]
    df = add_metrics(clean(make_raw(closes)))

    # 30 returns need 31 prices, so the first value is on the 31st row.
    assert df["volatility_30"][:30].isna().all()
    expected = pd.Series(closes).pct_change()[1:31].std() * 100
    assert df["volatility_30"][30] == pytest.approx(expected)


def test_metrics_do_not_mix_tickers(make_raw):
    raw = pd.concat([
        make_raw([100.0, 110.0], ticker="AAA.NS"),
        make_raw([500.0, 450.0], ticker="BBB.NS"),
    ])
    df = add_metrics(clean(raw))
    second_stock = df[df["ticker"] == "BBB.NS"]

    assert np.isnan(second_stock["daily_return_pct"].iloc[0])
    assert second_stock["daily_return_pct"].iloc[1] == pytest.approx(-10.0)


def test_transform_returns_expected_columns(make_raw):
    assert list(transform(make_raw([100.0, 101.0])).columns) == OUTPUT_COLUMNS


def test_incremental_result_matches_full_calculation(make_raw):
    """Loading new days on top of 30 stored rows must give the same metrics as
    calculating everything at once."""
    closes = [100.0 + (i * 7) % 13 for i in range(60)]
    raw = make_raw(closes)
    full = transform(raw)

    stored = full.iloc[:55]
    history = stored.tail(30)
    incremental = transform(raw.iloc[55:], history)

    assert len(incremental) == 5
    pd.testing.assert_frame_equal(
        incremental[METRIC_COLUMNS],
        full.iloc[55:][METRIC_COLUMNS].reset_index(drop=True),
    )


def test_new_data_replaces_overlapping_history(make_raw):
    history = transform(make_raw([100.0, 101.0]))
    result = transform(make_raw([100.0, 150.0]), history)

    assert result["close"].tolist() == [100.0, 150.0]
