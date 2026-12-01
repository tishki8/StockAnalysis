"""Tests for the database layer, using a temporary SQLite database."""

import pytest
from sqlalchemy import text

from load import get_engine, get_last_dates, get_recent_history, init_db, load
from transform import transform

STOCKS = {"TCS.NS": {"company_name": "Tata Consultancy Services", "sector": "IT"}}


@pytest.fixture
def engine(tmp_path):
    engine = get_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(engine)
    yield engine
    engine.dispose()


def query_one(engine, sql: str):
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar_one()


def test_loading_twice_creates_no_duplicates(engine, make_raw):
    prices = transform(make_raw([100.0, 101.0, 102.0]))
    load(engine, prices, STOCKS)
    load(engine, prices, STOCKS)

    assert query_one(engine, "SELECT COUNT(*) FROM daily_prices") == 3
    assert query_one(engine, "SELECT COUNT(*) FROM stocks") == 1


def test_upsert_updates_existing_row(engine, make_raw):
    load(engine, transform(make_raw([100.0])), STOCKS)
    load(engine, transform(make_raw([200.0])), STOCKS)

    assert query_one(engine, "SELECT close FROM daily_prices") == 200.0


def test_missing_metrics_are_stored_as_null(engine, make_raw):
    load(engine, transform(make_raw([100.0, 101.0])), STOCKS)

    assert query_one(engine, "SELECT COUNT(*) FROM daily_prices WHERE ma_7 IS NULL") == 2


def test_last_dates_and_recent_history(engine, make_raw):
    assert get_last_dates(engine) == {}
    assert get_recent_history(engine, ["TCS.NS"]).empty

    prices = transform(make_raw([100.0 + i for i in range(10)]))
    load(engine, prices, STOCKS)

    assert get_last_dates(engine)["TCS.NS"] == prices["date"].max().date()
    history = get_recent_history(engine, ["TCS.NS"], rows_per_ticker=4)
    assert sorted(history["close"]) == [106.0, 107.0, 108.0, 109.0]
