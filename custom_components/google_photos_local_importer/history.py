"""Indexed calendar matching for the On This Week view."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

from .const import (
    WINDOW_EXPANSION_STEP_DAYS,
    FallbackMode,
    HistoryMode,
    YearFilter,
)
from .database import LibraryDatabase
from .models import AssetRecord, HistoryOptions, HistorySelection


def parse_exact_years(value: str) -> tuple[int, ...]:
    """Parse a comma-separated list of positive year offsets."""
    parts = [part.strip() for part in value.replace(";", ",").split(",")]
    years: set[int] = set()
    for part in parts:
        if not part:
            continue
        year = int(part)
        if year < 1 or year > 200:
            raise ValueError("Year offsets must be between 1 and 200")
        years.add(year)
    if not years:
        raise ValueError("At least one year offset is required")
    return tuple(sorted(years))


def window_days_for_mode(mode: str, custom_days: int) -> int:
    """Return half-window days for a history mode."""
    return {
        HistoryMode.SAME_DAY: 0,
        HistoryMode.DAYS_3: 3,
        HistoryMode.DAYS_7: 7,
        HistoryMode.DAYS_14: 14,
        HistoryMode.CUSTOM_DAYS: custom_days,
    }.get(HistoryMode(mode), 0)


def month_day_keys_for_window(today: date, days: int) -> tuple[int, ...]:
    """Return seasonal month/day keys across leap and non-leap calendars.

    A union of a leap and non-leap reference window keeps February 29 close to
    both February 28 and March 1, while regular month/day matching remains
    intuitive and wraps naturally around New Year.
    """
    if days < 0:
        raise ValueError("Window days cannot be negative")
    keys: set[int] = set()
    for reference_year in (2000, 2001):
        centers: tuple[date, ...]
        try:
            centers = (date(reference_year, today.month, today.day),)
        except ValueError:
            centers = (
                date(reference_year, 2, 28),
                date(reference_year, 3, 1),
            )
        for center in centers:
            for offset in range(-days, days + 1):
                candidate = center + timedelta(days=offset)
                keys.add(candidate.month * 100 + candidate.day)
    return tuple(sorted(keys))


def _year_query(
    today: date, options: HistoryOptions
) -> tuple[int | None, tuple[int, ...] | None]:
    year_filter = YearFilter(options.year_filter)
    if year_filter is YearFilter.ALL_PREVIOUS_YEARS:
        return None, None
    if year_filter is YearFilter.LAST_3_YEARS:
        return today.year - 3, None
    if year_filter is YearFilter.LAST_5_YEARS:
        return today.year - 5, None
    if year_filter is YearFilter.LAST_10_YEARS:
        return today.year - 10, None
    return None, tuple(today.year - offset for offset in options.exact_years_ago)


class HistoryEngine:
    """Build On This Week selections from indexed database metadata."""

    def __init__(self, database: LibraryDatabase) -> None:
        """Initialize the history engine."""
        self._database = database

    async def async_select(
        self, today: date, options: HistoryOptions
    ) -> HistorySelection:
        """Select historical and optional fallback photographs."""
        mode = HistoryMode(options.mode)
        base_days = window_days_for_mode(mode, options.custom_window_days)
        effective_days = base_days
        minimum_year, exact_years = _year_query(today, options)

        async def query(days: int) -> list[AssetRecord]:
            if mode is HistoryMode.SAME_CALENDAR_WEEK:
                return await self._database.async_query_history(
                    month_day_keys=None,
                    iso_week=today.isocalendar().week,
                    current_year=today.year,
                    include_current_year=options.include_current_year,
                    minimum_year=minimum_year,
                    exact_years=exact_years,
                )
            return await self._database.async_query_history(
                month_day_keys=month_day_keys_for_window(today, days),
                iso_week=None,
                current_year=today.year,
                include_current_year=options.include_current_year,
                minimum_year=minimum_year,
                exact_years=exact_years,
            )

        historical = await query(effective_days)
        expandable = mode in {
            HistoryMode.DAYS_3,
            HistoryMode.DAYS_7,
            HistoryMode.DAYS_14,
            HistoryMode.CUSTOM_DAYS,
        }
        while (
            options.auto_expand
            and expandable
            and len(historical) < options.minimum_photos
            and effective_days < options.max_window_days
        ):
            effective_days = min(
                effective_days + WINDOW_EXPANSION_STEP_DAYS,
                options.max_window_days,
            )
            historical = await query(effective_days)

        fallback: list[AssetRecord] = []
        if (
            len(historical) < options.minimum_photos
            and FallbackMode(options.fallback_mode) is FallbackMode.NORMAL_COLLECTION
        ):
            candidates = await self._database.async_fallback_assets(
                asset.asset_id for asset in historical
            )
            candidates.sort(key=lambda asset: _daily_order(today, asset.asset_id))
            missing = options.minimum_photos - len(historical)
            fallback = candidates[:missing]

        if mode is HistoryMode.SAME_CALENDAR_WEEK:
            start = today - timedelta(days=today.weekday())
            end = start + timedelta(days=6)
        else:
            start = today - timedelta(days=effective_days)
            end = today + timedelta(days=effective_days)
        historical_years = tuple(sorted({asset.capture_year for asset in historical}))
        return HistorySelection(
            asset_ids=tuple(
                [asset.asset_id for asset in historical]
                + [asset.asset_id for asset in fallback]
            ),
            historical_count=len(historical),
            fallback_count=len(fallback),
            years=historical_years,
            base_window_days=base_days,
            effective_window_days=effective_days,
            window_start=start,
            window_end=end,
            mode=mode,
        )


def _daily_order(today: date, asset_id: int) -> bytes:
    return hashlib.sha256(f"{today.isoformat()}:{asset_id}".encode()).digest()
