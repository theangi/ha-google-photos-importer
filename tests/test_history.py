"""Calendar-window and historical selection tests."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from custom_components.google_photos_local_importer.const import (
    FallbackMode,
    HistoryMode,
    YearFilter,
)
from custom_components.google_photos_local_importer.history import (
    HistoryEngine,
    month_day_keys_for_window,
    parse_exact_years,
)
from custom_components.google_photos_local_importer.models import HistoryOptions

from .conftest import add_asset


def options(**changes: object) -> HistoryOptions:
    """Return validated defaults with selected changes."""
    values: dict[str, object] = {
        "mode": HistoryMode.DAYS_7,
        "custom_window_days": 7,
        "minimum_photos": 0,
        "max_window_days": 21,
        "auto_expand": False,
        "include_current_year": False,
        "year_filter": YearFilter.ALL_PREVIOUS_YEARS,
        "exact_years_ago": (1,),
        "fallback_mode": FallbackMode.NO_FALLBACK,
    }
    values.update(changes)
    return HistoryOptions(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("days", "included", "excluded"),
    [
        (3, (821, 824, 827), (820, 828)),
        (7, (817, 824, 831), (816, 901)),
        (14, (810, 824, 907), (809, 908)),
    ],
)
def test_rolling_windows(
    days: int, included: tuple[int, ...], excluded: tuple[int, ...]
) -> None:
    """Plus/minus windows contain exactly their inclusive boundaries."""
    keys = set(month_day_keys_for_window(date(2026, 8, 24), days))
    assert set(included) <= keys
    assert not set(excluded) & keys


def test_new_year_wrap_and_february_29() -> None:
    """Seasonal keys wrap years and map leap day near both adjacent dates."""
    new_year = set(month_day_keys_for_window(date(2026, 1, 3), 7))
    assert {1227, 1231, 101, 110} <= new_year
    assert 1226 not in new_year
    assert 111 not in new_year

    leap_day = set(month_day_keys_for_window(date(2028, 2, 29), 0))
    assert leap_day == {228, 229, 301}


def test_parse_exact_years() -> None:
    """Exact-year input accepts multiple separators and rejects unsafe offsets."""
    assert parse_exact_years("5, 1;3,3") == (1, 3, 5)
    with pytest.raises(ValueError):
        parse_exact_years("0")
    with pytest.raises(ValueError):
        parse_exact_years("")


@pytest.mark.asyncio
async def test_excludes_current_year_and_filters_exact_years(
    database, tmp_path: Path
) -> None:
    """Current-year exclusion and exact years-ago filtering compose correctly."""
    tz = ZoneInfo("Europe/Rome")
    for year in (2026, 2025, 2024, 2023):
        await add_asset(
            database,
            tmp_path,
            datetime(year, 8, 24, 12, tzinfo=tz),
            google_id=f"id-{year}",
            sha256=f"{year:064x}",
        )
    engine = HistoryEngine(database)
    all_previous = await engine.async_select(date(2026, 8, 24), options())
    assert all_previous.years == (2023, 2024, 2025)
    assert all_previous.historical_count == 3

    exact = await engine.async_select(
        date(2026, 8, 24),
        options(
            year_filter=YearFilter.EXACT_YEARS_AGO,
            exact_years_ago=(1, 3),
        ),
    )
    assert exact.years == (2023, 2025)
    assert exact.historical_count == 2

    with_current = await engine.async_select(
        date(2026, 8, 24), options(include_current_year=True)
    )
    assert with_current.years == (2023, 2024, 2025, 2026)


@pytest.mark.asyncio
async def test_auto_expand_stops_at_minimum(database, tmp_path: Path) -> None:
    """A sparse seven-day result expands to fourteen days and then stops."""
    tz = ZoneInfo("Europe/Rome")
    for index, day in enumerate((24, 10), start=1):
        await add_asset(
            database,
            tmp_path,
            datetime(2025, 8, day, 12, tzinfo=tz),
            google_id=f"expand-{index}",
            sha256=f"{100 + index:064x}",
        )
    selected = await HistoryEngine(database).async_select(
        date(2026, 8, 24),
        options(minimum_photos=2, auto_expand=True, max_window_days=21),
    )
    assert selected.historical_count == 2
    assert selected.effective_window_days == 14
    assert selected.fallback_count == 0


@pytest.mark.asyncio
async def test_max_window_and_normal_fallback(database, tmp_path: Path) -> None:
    """Fallback deterministically fills only after expansion reaches its cap."""
    tz = ZoneInfo("Europe/Rome")
    for index, (month, day) in enumerate(((8, 24), (1, 10), (3, 12)), start=1):
        await add_asset(
            database,
            tmp_path,
            datetime(2025 - index, month, day, 12, tzinfo=tz),
            google_id=f"fallback-{index}",
            sha256=f"{200 + index:064x}",
        )
    selected = await HistoryEngine(database).async_select(
        date(2026, 8, 24),
        options(
            minimum_photos=3,
            auto_expand=True,
            max_window_days=14,
            fallback_mode=FallbackMode.NORMAL_COLLECTION,
        ),
    )
    assert selected.effective_window_days == 14
    assert selected.historical_count == 1
    assert selected.fallback_count == 2
    assert len(selected.asset_ids) == 3


@pytest.mark.asyncio
async def test_same_iso_week_is_documented_calendar_week(
    database, tmp_path: Path
) -> None:
    """ISO week matching crosses December/January via stored ISO week numbers."""
    tz = ZoneInfo("Europe/Rome")
    await add_asset(
        database,
        tmp_path,
        datetime(2024, 12, 31, 12, tzinfo=tz),
        google_id="iso-week-one",
        sha256=f"{301:064x}",
    )
    selected = await HistoryEngine(database).async_select(
        date(2026, 1, 2), options(mode=HistoryMode.SAME_CALENDAR_WEEK)
    )
    assert selected.historical_count == 1
    assert selected.window_start == date(2025, 12, 29)
    assert selected.window_end == date(2026, 1, 4)
