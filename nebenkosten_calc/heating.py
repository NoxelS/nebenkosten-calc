"""Heating (Fernwärme) consumption extrapolation using an HDD-weighted seasonal model.

Model:
- Compute total observed consumption and map it against the HDD-weighted calendar.
- Derive a normalised heating-intensity rate (kWh per unit of HDD weight).
- Compute standard deviation of per-month HDD-normalised rates (where data exists).
- Apply a configurable minimum floor to the spread.
- Project remaining months using their HDD weight * (mean_rate +/- std_rate).
- Report min / expected / max total consumption for the full year.
"""

from __future__ import annotations

import calendar
import datetime
import math
from collections import defaultdict

from nebenkosten_calc.forecast import ForecastResult
from nebenkosten_calc.readings import Reading


def _month_key(date: datetime.date) -> tuple[int, int]:
    return date.year, date.month


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _months_in_period(start: datetime.date, end: datetime.date) -> list[tuple[int, int]]:
    """Return ordered list of (year, month) tuples for all months overlapping [start, end)."""
    months = []
    current = start.replace(day=1)
    end_month = end.replace(day=1)
    while current < end_month:
        months.append((current.year, current.month))
        if current.month == 12:
            current = current.replace(year=current.year + 1, month=1)
        else:
            current = current.replace(month=current.month + 1)
    return months


def _interpolate_consumption_by_hdd(
    readings: list[Reading],
    hdd_weights: dict[int, float],
) -> dict[tuple[int, int], float]:
    """Distribute consumption between consecutive readings proportionally to HDD weights.

    Returns a mapping of (year, month) → estimated kWh consumed in that month.
    """
    month_consumption: dict[tuple[int, int], float] = defaultdict(float)

    for i in range(1, len(readings)):
        r_start = readings[i - 1]
        r_end = readings[i]
        interval_kwh = r_end.value - r_start.value
        interval_months = _months_in_period(r_start.date, r_end.date)

        # Build fractional coverage for each month in the interval
        total_weight = 0.0
        month_weights: dict[tuple[int, int], float] = {}

        for ym in interval_months:
            year, month = ym
            dim = _days_in_month(year, month)
            month_start = datetime.date(year, month, 1)
            month_end_excl = datetime.date(year + 1, 1, 1) if month == 12 else datetime.date(year, month + 1, 1)

            # Clip to the reading interval
            effective_start = max(month_start, r_start.date)
            effective_end = min(month_end_excl, r_end.date)
            if effective_end <= effective_start:
                continue

            covered_days = (effective_end - effective_start).days
            fraction = covered_days / dim
            w = hdd_weights[month] * fraction
            month_weights[ym] = w
            total_weight += w

        if total_weight == 0:
            continue

        for ym, w in month_weights.items():
            month_consumption[ym] += interval_kwh * (w / total_weight)

    return dict(month_consumption)


def extrapolate(
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
    hdd_weights: dict[int, float],
    variance_floor_pct: float,
) -> ForecastResult:
    """Extrapolate heating consumption to the full billing period.

    Args:
        readings: Chronologically sorted cumulative kWh readings (at least one).
        billing_start: First day of the billing period (inclusive).
        billing_end: First day after the billing period (exclusive).
        hdd_weights: Normalised monthly HDD weights keyed by month number (1-12).
        variance_floor_pct: Minimum uncertainty as a percentage of the expected value.

    Returns:
        ForecastResult with observed consumption, projected range, and totals.
    """
    if not readings:
        raise ValueError("At least one heating reading is required")

    all_sorted = sorted(readings, key=lambda r: r.date)

    # Determine last known reading within or before the billing period
    pre_and_in = [r for r in all_sorted if r.date < billing_end]
    last_reading = pre_and_in[-1] if pre_and_in else all_sorted[0]

    # Observed kWh: from readings inside (or anchored before) the billing period
    pre_readings = [r for r in all_sorted if r.date < billing_start]
    anchor = pre_readings[-1] if pre_readings else None
    period_readings = [r for r in all_sorted if billing_start <= r.date < billing_end]

    if period_readings:
        if anchor is not None:
            observed_kwh = last_reading.value - anchor.value
        else:
            observed_kwh = last_reading.value - period_readings[0].value
    else:
        observed_kwh = 0.0

    # Distribute observed consumption across months proportionally by HDD weight
    relevant_readings = ([anchor] if anchor else []) + period_readings
    if len(relevant_readings) >= 2:
        month_consumption = _interpolate_consumption_by_hdd(relevant_readings, hdd_weights)
    else:
        month_consumption = {}

    # Derive per-month HDD-normalised rate (kWh per unit weight per day)
    # rate[ym] = consumption[ym] / (hdd_weights[month] * days_in_month)
    month_rates: list[float] = []
    for ym, kwh in month_consumption.items():
        _, month = ym
        w = hdd_weights[month]
        dim = _days_in_month(ym[0], ym[1])
        denom = w * dim
        if denom > 0:
            month_rates.append(kwh / denom)

    if month_rates:
        n = len(month_rates)
        mean_rate = sum(month_rates) / n
        variance = sum((r - mean_rate) ** 2 for r in month_rates) / n
        std_rate = math.sqrt(variance)
    else:
        mean_rate = 0.0
        std_rate = 0.0

    # Apply variance floor
    floor = mean_rate * variance_floor_pct / 100.0
    effective_std = max(std_rate, floor)

    # Project remaining months (from last_reading.date to billing_end)
    # Spread accumulates linearly across months: systematic uncertainty (seasonal
    # weather variation, model error) dominates, so it is proportional to time,
    # not √(time).
    remaining_months = _months_in_period(last_reading.date, billing_end)
    # Exclude months already fully covered
    projected_expected = 0.0
    projected_spread = 0.0

    for ym in remaining_months:
        year, month = ym
        month_start = datetime.date(year, month, 1)
        month_end_excl = datetime.date(year + 1, 1, 1) if month == 12 else datetime.date(year, month + 1, 1)

        # Only project from last_reading onwards
        effective_start = max(month_start, last_reading.date)
        effective_end = min(month_end_excl, billing_end)
        if effective_end <= effective_start:
            continue

        covered_days = (effective_end - effective_start).days
        w = hdd_weights[month]

        projected_expected += mean_rate * w * covered_days
        projected_spread += effective_std * w * covered_days

    projected_min = max(0.0, projected_expected - projected_spread)
    projected_max = projected_expected + projected_spread

    total_expected = observed_kwh + projected_expected
    total_min = observed_kwh + projected_min
    total_max = observed_kwh + projected_max

    return ForecastResult(
        observed_kwh=observed_kwh,
        projected_kwh=projected_expected,
        expected_kwh=total_expected,
        min_kwh=total_min,
        max_kwh=total_max,
    )
