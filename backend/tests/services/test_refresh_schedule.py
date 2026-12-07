"""REQ-43: the market refresh schedule (D11 as changed by the user on 2026-12-06)."""
import os
import sys
from datetime import date, datetime, timezone

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services import refresh_schedule as schedule  # noqa: E402
from services.refresh_schedule import BIST, CLOSE, COMMODITIES, HELD, LISTED, UNLISTED, US  # noqa: E402

WEDNESDAY_WINTER = date(2026, 12, 9)
WEDNESDAY_SUMMER = date(2026, 7, 8)


def _at(market, day, hour, minute):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=market.tz)


def _run(market, times):
    """Due groups at each local (hour, minute) in order, carrying the state like the worker."""
    last, result = {}, []
    for hour, minute in times:
        due, last = schedule.due_groups(market, _at(market, WEDNESDAY_WINTER, hour, minute), last)
        result.append(due)
    return result


def test_us_listed_and_unlisted_hourly_held_every_15_minutes():
    due = _run(US, [(9, 30), (9, 45), (10, 0), (10, 15), (10, 30)])
    assert due == [frozenset({LISTED, UNLISTED, HELD}), frozenset({HELD}), frozenset({HELD}),
                   frozenset({HELD}), frozenset({LISTED, UNLISTED, HELD})]


def test_bist_listed_every_30_minutes_unlisted_hourly():
    due = _run(BIST, [(10, 0), (10, 15), (10, 30), (11, 0)])
    assert due == [frozenset({LISTED, UNLISTED, HELD}), frozenset({HELD}), frozenset({LISTED, HELD}),
                   frozenset({LISTED, UNLISTED, HELD})]


def test_one_close_of_day_refresh_after_the_close_and_none_while_closed():
    due = _run(US, [(15, 55), (16, 5), (16, 15), (16, 20), (20, 0)])
    assert due[1] == frozenset()            # closed, before the close-of-day time
    assert due[2] == frozenset({CLOSE})
    assert due[3] == due[4] == frozenset()  # once per day


def test_nothing_on_a_weekend_and_no_close_refresh():
    saturday = date(2026, 12, 12)
    for market in (US, BIST, COMMODITIES):
        due, _ = schedule.due_groups(market, _at(market, saturday, 12, 0), {})
        assert due == frozenset()
        due, _ = schedule.due_groups(market, _at(market, saturday, 23, 0), {})
        assert due == frozenset()


@pytest.mark.parametrize("day, hour, minute, is_open", [
    (date(2026, 12, 9), 17, 30, False),   # daily break 17:00-18:00 ET
    (date(2026, 12, 9), 18, 0, True),
    (date(2026, 12, 11), 17, 0, False),   # Friday close
    (date(2026, 12, 13), 17, 59, False),  # Sunday before the open
    (date(2026, 12, 13), 18, 5, True),
])
def test_commodity_hours(day, hour, minute, is_open):
    assert COMMODITIES.is_open(_at(COMMODITIES, day, hour, minute)) is is_open


def test_a_restart_refreshes_every_open_group_once():
    due, last = schedule.due_groups(BIST, _at(BIST, WEDNESDAY_WINTER, 14, 40), {})
    assert due == frozenset({LISTED, UNLISTED, HELD})
    due, _ = schedule.due_groups(BIST, _at(BIST, WEDNESDAY_WINTER, 14, 44), last)
    assert due == frozenset()


@pytest.mark.parametrize("day", [WEDNESDAY_WINTER, WEDNESDAY_SUMMER])
def test_weekday_yahoo_budget_is_about_7000(day):
    us = schedule.weekday_budget(US, day, listed=503, unlisted=61)
    bist = schedule.weekday_budget(BIST, day, listed=100, unlisted=19)
    commodities = schedule.weekday_budget(COMMODITIES, day, listed=13, unlisted=0)

    assert (us.listed_refreshes, us.unlisted_refreshes, us.close_refreshes) == (7, 7, 1)
    assert (bist.listed_refreshes, bist.unlisted_refreshes, bist.close_refreshes) == (16, 8, 1)
    assert (commodities.listed_refreshes, commodities.close_refreshes) == (46, 1)
    assert (us.base_requests, bist.base_requests, commodities.base_requests) == (4512, 1871, 611)
    assert us.base_requests + bist.base_requests + commodities.base_requests == 6994
    # Held symbols cost one request each on these extra 15-minute ticks.
    assert (us.extra_held_ticks, bist.extra_held_ticks, commodities.extra_held_ticks) == (19, 16, 46)


def test_crypto_every_5_minutes_all_week():
    sunday = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)
    due, slot = schedule.crypto_due(sunday, None)
    assert due
    assert schedule.crypto_due(sunday.replace(minute=4), slot) == (False, slot)
    assert schedule.crypto_due(sunday.replace(minute=5), slot)[0]


def test_crypto_history_once_per_utc_day():
    late = datetime(2026, 12, 9, 23, 59, tzinfo=timezone.utc)
    due, day = schedule.crypto_history_due(late, None)
    assert due and day == date(2026, 12, 9)
    assert not schedule.crypto_history_due(late, day)[0]
    assert schedule.crypto_history_due(datetime(2026, 12, 10, 0, 1, tzinfo=timezone.utc), day)[0]


def test_gold_and_fx_every_30_minutes_in_istanbul_hours():
    istanbul = schedule.ISTANBUL
    morning = datetime(2026, 12, 9, 9, 10, tzinfo=istanbul)
    due, slot = schedule.gold_fx_due(morning, None)
    assert due
    assert not schedule.gold_fx_due(morning.replace(minute=25), slot)[0]
    assert schedule.gold_fx_due(morning.replace(minute=30), slot)[0]
    assert not schedule.gold_fx_due(datetime(2026, 12, 9, 19, 30, tzinfo=istanbul), None)[0]
    assert not schedule.gold_fx_due(datetime(2026, 12, 12, 12, 0, tzinfo=istanbul), None)[0]


def test_refresh_interval_env_var_is_not_read():
    """REQ-50a: the schedule comes only from refresh_schedule.py."""
    import inspect
    import pathlib

    import workers

    assert list(inspect.signature(workers.start_periodic_refresh).parameters) == []
    backend = pathlib.Path(BACKEND_DIR)
    for name in ("main.py", "workers.py", "services/refresh_schedule.py"):
        assert "REFRESH_INTERVAL_MINUTES" not in (backend / name).read_text(encoding="utf-8")
