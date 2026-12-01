"""Tests for the data quality checks."""

import numpy as np
import pandas as pd
import pytest

from transform import DataQualityError, clean, run_quality_checks, transform


@pytest.fixture
def good(make_raw) -> pd.DataFrame:
    return clean(make_raw([100.0, 101.0, 102.0]))


def test_good_data_passes(good):
    run_quality_checks(good)  # no exception


def test_null_close_fails(good):
    good.loc[1, "close"] = np.nan
    with pytest.raises(DataQualityError, match="null close"):
        run_quality_checks(good)


@pytest.mark.parametrize("column", ["open", "high", "low", "close"])
def test_negative_price_fails(good, column):
    good.loc[0, column] = -1.0
    with pytest.raises(DataQualityError, match="negative price"):
        run_quality_checks(good)


def test_negative_volume_fails(good):
    good.loc[0, "volume"] = -5
    with pytest.raises(DataQualityError, match="negative volume"):
        run_quality_checks(good)


def test_duplicate_key_fails(good):
    duplicated = pd.concat([good, good.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataQualityError, match="duplicate"):
        run_quality_checks(duplicated)


def test_all_failures_are_reported_together(good):
    good.loc[0, "volume"] = -5
    good.loc[1, "close"] = np.nan
    with pytest.raises(DataQualityError) as error:
        run_quality_checks(good)
    assert "null close" in str(error.value)
    assert "negative volume" in str(error.value)


def test_failures_are_logged(good, caplog):
    good.loc[0, "volume"] = -5
    with pytest.raises(DataQualityError):
        run_quality_checks(good)
    assert "negative volume" in caplog.text


def test_transform_stops_on_bad_data(make_raw):
    raw = make_raw([100.0, -101.0])
    with pytest.raises(DataQualityError):
        transform(raw)


def test_missing_column_fails(make_raw):
    with pytest.raises(DataQualityError, match="missing columns"):
        transform(make_raw([100.0]).drop(columns="Close"))
