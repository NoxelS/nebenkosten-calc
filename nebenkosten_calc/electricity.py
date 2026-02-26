"""Electricity consumption extrapolation with a seasonal boiler component.

Model:
- Compute daily kWh consumption for each consecutive pair of readings.
- Calculate mean and standard deviation of daily rates.
- Apply a configurable minimum floor to the spread (variance_floor_pct).
- Split the mean rate into a seasonal boiler component and a flat base component:
    boiler_rate = mean_rate * boiler_fraction
    base_rate   = mean_rate * (1 - boiler_fraction)
- Project base_rate linearly over remaining days.
- Project boiler_rate seasonally using monthly electricity_weights (derived from
  cold-water inlet temperatures: higher weight when cold water is colder).
- Combine both components for the total projected consumption.

Uncertainty has two independent sources that are combined:
1. Rate uncertainty: spread = effective_std * remaining_days  (linear scaling)
2. Boiler fraction uncertainty: three fractions (min / avg / max) produce three
   independent projection centres. The centre with the lowest projected kWh value
   absorbs the downward rate spread (min scenario); the highest absorbs the upward
   spread (max scenario). Which fraction gives the lower/higher projection depends
   on the remaining season -- a high boiler fraction concentrates load in winter,
   so it may project less than a low fraction when the remaining window is summer-heavy.
"""

from __future__ import annotations

import calendar
import datetime
import math

from nebenkosten_calc.forecast import ForecastResult
from nebenkosten_calc.readings import Reading


def _daily_rates(readings: list[Reading]) -> list[float]:
    """Return kWh/day for each consecutive pair of readings."""
    rates: list[float] = []
    for i in range(1, len(readings)):
        delta_kwh = readings[i].value - readings[i - 1].value
        delta_days = (readings[i].date - readings[i - 1].date).days
        if delta_days > 0:
            rates.append(delta_kwh / delta_days)
    return rates


def _mean_and_std(values: list[float]) -> tuple[float, float]:
    """Return (mean, population std) for a list of values."""
    if not values:
        return 0.0, 0.0
    n = len(values)
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / n
    return mean, math.sqrt(variance)


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _months_in_period(start: datetime.date, end: datetime.date) -> list[tuple[int, int]]:
    """Return ordered (year, month) pairs for every month overlapping [start, end)."""
    months: list[tuple[int, int]] = []
    current = start.replace(day=1)
    end_month = end.replace(day=1)
    while current < end_month:
        months.append((current.year, current.month))
        if current.month == 12:
            current = current.replace(year=current.year + 1, month=1)
        else:
            current = current.replace(month=current.month + 1)
    return months


def _project_seasonal(
    start: datetime.date,
    end: datetime.date,
    daily_rate: float,
    electricity_weights: dict[int, float],
) -> float:
    """Project seasonal (boiler) kWh for [start, end) using electricity weights.

    Treats ``daily_rate`` as the *annual-average* boiler daily rate.  The full-year
    boiler load is ``daily_rate * 365``.  Each calendar month receives a share of
    that annual load proportional to its ``electricity_weight``.  For a partial
    projection window, only the portion of each month covered by [start, end) is
    included.

    This means the total projected kWh depends on **which** months the window
    covers:
    - A summer-heavy window produces *less* than ``daily_rate * remaining_days``
      (because summer weights are below the annual average).
    - A winter-heavy window produces *more*.
    - A full-year window exactly equals ``daily_rate * 365``.

    Args:
        start: First day of projection window (inclusive).
        end: End of projection window (exclusive).
        daily_rate: Annual-average boiler daily rate (kWh/day).
        electricity_weights: Normalised monthly weights (sum = 1.0 over 12 months).

    Returns:
        Total projected seasonal kWh for the window.
    """
    remaining_days = (end - start).days
    if remaining_days <= 0:
        return 0.0

    annual_total = daily_rate * 365

    total = 0.0
    for year, month in _months_in_period(start, end):
        dim = _days_in_month(year, month)
        month_start = datetime.date(year, month, 1)
        month_end = datetime.date(year + 1, 1, 1) if month == 12 else datetime.date(year, month + 1, 1)
        eff_start = max(month_start, start)
        eff_end = min(month_end, end)
        if eff_end <= eff_start:
            continue
        covered_days = (eff_end - eff_start).days
        # This month's share of the annual load, scaled by coverage fraction
        total += annual_total * electricity_weights[month] * covered_days / dim
    return total


def _project_total(
    last_reading_date: datetime.date,
    billing_end: datetime.date,
    mean_rate: float,
    boiler_fraction: float,
    electricity_weights: dict[int, float],
) -> float:
    """Project total kWh from last_reading_date to billing_end for a given boiler fraction."""
    remaining_days = max((billing_end - last_reading_date).days, 0)
    base_rate = mean_rate * (1.0 - boiler_fraction)
    boiler_rate = mean_rate * boiler_fraction
    base_projected = base_rate * remaining_days
    boiler_projected = _project_seasonal(last_reading_date, billing_end, boiler_rate, electricity_weights)
    return base_projected + boiler_projected


def extrapolate(
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
    variance_floor_pct: float,
    boiler_fraction_min: float,
    boiler_fraction_avg: float,
    boiler_fraction_max: float,
    electricity_weights: dict[int, float],
) -> ForecastResult:
    """Extrapolate electricity consumption to the full billing period.

    Combines two uncertainty sources:
    - Rate uncertainty: ``effective_std * remaining_days`` (linear, from meter-reading variance)
    - Boiler fraction uncertainty: three separate fractions produce three projection centres.
      The fraction that yields the *lower* projected kWh (depends on the remaining season)
      absorbs the downward rate spread to form the min scenario; the fraction that yields
      the *higher* projected kWh absorbs the upward spread to form the max scenario.
      The **expected** scenario always uses ``boiler_fraction_avg``.

    Args:
        readings: Chronologically sorted cumulative kWh readings (at least one).
        billing_start: First day of the billing period (inclusive).
        billing_end: First day after the billing period (exclusive).
        variance_floor_pct: Minimum uncertainty as a percentage of the mean daily rate.
        boiler_fraction_min: Lower-bound boiler share estimate (0-1).
        boiler_fraction_avg: Central-estimate boiler share (0-1); used for expected scenario.
        boiler_fraction_max: Upper-bound boiler share estimate (0-1).
        electricity_weights: Normalised monthly boiler weights keyed by month number (1-12).

    Returns:
        ForecastResult with observed consumption, projected range, and totals.
    """
    if not readings:
        raise ValueError("At least one electricity reading is required")

    # Consumption observed within or at the boundary of the billing period.
    period_readings = [r for r in readings if billing_start <= r.date <= billing_end]

    # Include the latest reading before billing_start as an anchor if available
    pre_readings = [r for r in readings if r.date < billing_start]
    anchor = pre_readings[-1] if pre_readings else None

    # Observed kWh: from anchor (or first period reading) to last period reading
    if period_readings:
        last_reading = period_readings[-1]
        if anchor is not None:
            observed_kwh = last_reading.value - anchor.value
        else:
            observed_kwh = last_reading.value - period_readings[0].value
    elif anchor is not None:
        last_reading = anchor
        observed_kwh = 0.0
    else:
        last_reading = readings[0]
        observed_kwh = 0.0

    # Compute daily rates from all consecutive reading pairs available
    all_sorted = sorted(readings, key=lambda r: r.date)
    daily_rates = _daily_rates(all_sorted)

    if not daily_rates:
        mean_rate = 0.0
        std_rate = 0.0
    else:
        mean_rate, std_rate = _mean_and_std(daily_rates)

    # Apply variance floor (linear scaling — see module docstring)
    floor = mean_rate * variance_floor_pct / 100.0
    effective_std = max(std_rate, floor)

    # Rate-uncertainty spread (still linear with remaining days)
    remaining_days = max((billing_end - last_reading.date).days, 0)
    projected_spread = effective_std * remaining_days if remaining_days > 0 else 0.0

    # Three independent projection centres, one per boiler fraction scenario.
    # Note: which fraction produces higher/lower kWh depends on the remaining season.
    # Higher boiler fraction concentrates load in winter; if the remaining window is
    # summer-heavy, the high-fraction projection can be *lower* than the low-fraction one.
    # We therefore assign min/max by actual projected value, not by fraction label.
    proj_bf_min = _project_total(last_reading.date, billing_end, mean_rate, boiler_fraction_min, electricity_weights)
    proj_avg_centre = _project_total(
        last_reading.date, billing_end, mean_rate, boiler_fraction_avg, electricity_weights
    )
    proj_bf_max = _project_total(last_reading.date, billing_end, mean_rate, boiler_fraction_max, electricity_weights)

    # The extreme projection centres (by value) absorb the rate spread.
    proj_low = min(proj_bf_min, proj_bf_max)
    proj_high = max(proj_bf_min, proj_bf_max)

    projected_min = max(0.0, proj_low - projected_spread)
    # Expected scenario: average fraction centre (no spread applied to centre value)
    projected_expected = proj_avg_centre
    projected_max = proj_high + projected_spread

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
