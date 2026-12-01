"""Tests for the extract helpers. No network access is needed."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import config
from extract import get_start_date, has_weekday, latest_complete_date, with_retry

IST = ZoneInfo("Asia/Kolkata")


def test_today_is_skipped_before_the_market_data_is_ready():
    during_market = datetime(2026, 3, 10, 11, 0, tzinfo=IST)
    assert latest_complete_date(during_market) == date(2026, 3, 9)


def test_today_is_included_after_the_cut_off():
    evening = datetime(2026, 3, 10, 18, 0, tzinfo=IST)
    assert latest_complete_date(evening) == date(2026, 3, 10)


def test_first_run_backfills_one_year():
    end = date(2026, 3, 10)
    assert get_start_date(None, end) == end - timedelta(days=config.BACKFILL_DAYS)


def test_later_runs_start_after_the_last_stored_date():
    assert get_start_date(date(2026, 3, 5), date(2026, 3, 10)) == date(2026, 3, 6)


@pytest.mark.parametrize("start, end, expected", [
    (date(2026, 3, 7), date(2026, 3, 8), False),   # Saturday to Sunday
    (date(2026, 3, 7), date(2026, 3, 9), True),    # includes Monday
    (date(2026, 3, 11), date(2026, 3, 10), False), # already up to date
])
def test_has_weekday(start, end, expected):
    assert has_weekday(start, end) is expected


def test_retry_succeeds_after_failures():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("temporary")
        return "ok"

    assert with_retry(flaky, "test", retries=3, delay=0) == "ok"
    assert len(calls) == 3


def test_retry_gives_up_and_raises():
    def broken():
        raise ConnectionError("down")

    with pytest.raises(ConnectionError):
        with_retry(broken, "test", retries=2, delay=0)
