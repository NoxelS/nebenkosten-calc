"""Shared report data structures used by both CLI and PDF report generation.

Extracts all derived values (contracted costs, differences, percentages,
per-tenant breakdowns) into frozen dataclasses so that presentation layers
(CLI tables, PDF report) consume pre-computed data without duplicating logic.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

from nebenkosten_calc.config import Config
from nebenkosten_calc.forecast import CostResult, ForecastResult
from nebenkosten_calc.readings import Reading

# ---------------------------------------------------------------------------
# Per-utility report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UtilityReport:
    """All derived values for one utility (electricity or heating)."""

    name: str  # "Electricity" or "Heating (Fernwaerme)"

    # Raw inputs
    forecast: ForecastResult
    cost: CostResult
    contracted_kwh: float
    price_per_kwh: float
    base_price_yearly: float
    readings: list[Reading]

    # Observed date range string
    obs_date_range: str  # "YYYY-MM-DD -> YYYY-MM-DD"

    # Contracted costs
    contracted_energy_cost: float  # contracted_kwh * price_per_kwh
    contracted_total_cost: float  # contracted_energy_cost + base_price_yearly

    # Forecast energy cost (total cost minus Grundpreis)
    forecast_energy_min: float
    forecast_energy_exp: float
    forecast_energy_max: float

    # Projected remainder (min/max delta from observed)
    projected_min_kwh: float
    projected_max_kwh: float

    # Differences: forecast - contracted
    diff_kwh_min: float
    diff_kwh_exp: float
    diff_kwh_max: float
    diff_eur_min: float
    diff_eur_exp: float
    diff_eur_max: float

    # Percentage difference vs contracted
    diff_pct_min: float  # (diff_eur_min / contracted_total_cost) * 100
    diff_pct_exp: float
    diff_pct_max: float


# ---------------------------------------------------------------------------
# Combined / WG / per-tenant report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CombinedReport:
    """Combined totals across all utilities, plus WG and per-tenant breakdowns."""

    tenants: int
    billing_months: int  # always 12

    # Combined totals
    total_contracted: float
    total_forecast_min: float
    total_forecast_exp: float
    total_forecast_max: float

    # Combined differences
    diff_min: float
    diff_exp: float
    diff_max: float
    diff_pct_min: float
    diff_pct_exp: float
    diff_pct_max: float

    # Per-month (WG total)
    total_contracted_pm: float
    total_min_pm: float
    total_exp_pm: float
    total_max_pm: float
    diff_min_pm: float
    diff_exp_pm: float
    diff_max_pm: float

    # Per-tenant (annual)
    contracted_pt: float
    min_pt: float
    exp_pt: float
    max_pt: float
    diff_min_pt: float
    diff_exp_pt: float
    diff_max_pt: float

    # Per-tenant per-month
    contracted_ptpm: float
    min_ptpm: float
    exp_ptpm: float
    max_ptpm: float
    diff_min_ptpm: float
    diff_exp_ptpm: float
    diff_max_ptpm: float


# ---------------------------------------------------------------------------
# Reading detail row (for the readings table in the report)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReadingRow:
    """One row in the meter readings detail table."""

    date: datetime.date
    meter_value: float
    delta_kwh: float | None  # None for the first reading
    days_since_prev: int | None  # None for the first reading
    daily_rate: float | None  # kWh/day, None for the first reading


# ---------------------------------------------------------------------------
# Top-level report data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReportData:
    """Aggregated report data consumed by both CLI and PDF report."""

    # Metadata
    billing_start: datetime.date
    billing_end: datetime.date
    today: datetime.date
    tenants: int
    elapsed_days: int
    total_days: int
    progress_pct: float  # 0-100

    # Per-utility reports
    electricity: UtilityReport
    heating: UtilityReport

    # Combined
    combined: CombinedReport

    # Reading detail tables
    elec_reading_rows: list[ReadingRow]
    heat_reading_rows: list[ReadingRow]

    # Config reference (for the configuration summary section)
    config: Config

    # Chart path (for embedding in PDF)
    chart_path: Path

    # Generation timestamp
    generated_at: datetime.datetime


# ---------------------------------------------------------------------------
# Builder functions
# ---------------------------------------------------------------------------


def _obs_date_range(
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
) -> str:
    """Return 'YYYY-MM-DD -> YYYY-MM-DD' for the observed reading window."""
    period = [r for r in readings if billing_start <= r.date <= billing_end]
    pre = [r for r in readings if r.date < billing_start]
    anchor = pre[-1] if pre else None

    start = anchor.date if anchor else (period[0].date if period else billing_start)
    end = period[-1].date if period else billing_start
    return f"{start} -> {end}"


def _build_utility_report(
    name: str,
    forecast: ForecastResult,
    cost: CostResult,
    contracted_kwh: float,
    price_per_kwh: float,
    base_price_yearly: float,
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
) -> UtilityReport:
    contracted_energy_cost = contracted_kwh * price_per_kwh
    contracted_total_cost = contracted_energy_cost + base_price_yearly

    forecast_energy_min = cost.min_eur - base_price_yearly
    forecast_energy_exp = cost.expected_eur - base_price_yearly
    forecast_energy_max = cost.max_eur - base_price_yearly

    projected_min_kwh = forecast.min_kwh - forecast.observed_kwh
    projected_max_kwh = forecast.max_kwh - forecast.observed_kwh

    diff_kwh_min = forecast.min_kwh - contracted_kwh
    diff_kwh_exp = forecast.expected_kwh - contracted_kwh
    diff_kwh_max = forecast.max_kwh - contracted_kwh
    diff_eur_min = cost.min_eur - contracted_total_cost
    diff_eur_exp = cost.expected_eur - contracted_total_cost
    diff_eur_max = cost.max_eur - contracted_total_cost

    diff_pct_min = (diff_eur_min / contracted_total_cost * 100) if contracted_total_cost else 0.0
    diff_pct_exp = (diff_eur_exp / contracted_total_cost * 100) if contracted_total_cost else 0.0
    diff_pct_max = (diff_eur_max / contracted_total_cost * 100) if contracted_total_cost else 0.0

    return UtilityReport(
        name=name,
        forecast=forecast,
        cost=cost,
        contracted_kwh=contracted_kwh,
        price_per_kwh=price_per_kwh,
        base_price_yearly=base_price_yearly,
        readings=readings,
        obs_date_range=_obs_date_range(readings, billing_start, billing_end),
        contracted_energy_cost=contracted_energy_cost,
        contracted_total_cost=contracted_total_cost,
        forecast_energy_min=forecast_energy_min,
        forecast_energy_exp=forecast_energy_exp,
        forecast_energy_max=forecast_energy_max,
        projected_min_kwh=projected_min_kwh,
        projected_max_kwh=projected_max_kwh,
        diff_kwh_min=diff_kwh_min,
        diff_kwh_exp=diff_kwh_exp,
        diff_kwh_max=diff_kwh_max,
        diff_eur_min=diff_eur_min,
        diff_eur_exp=diff_eur_exp,
        diff_eur_max=diff_eur_max,
        diff_pct_min=diff_pct_min,
        diff_pct_exp=diff_pct_exp,
        diff_pct_max=diff_pct_max,
    )


def _build_combined_report(
    config: Config,
    elec_cost: CostResult,
    heat_cost: CostResult,
    elec_contracted_total: float,
    heat_contracted_total: float,
) -> CombinedReport:
    n = config.tenants
    billing_months = 12

    total_contracted = elec_contracted_total + heat_contracted_total
    total_min = elec_cost.min_eur + heat_cost.min_eur
    total_exp = elec_cost.expected_eur + heat_cost.expected_eur
    total_max = elec_cost.max_eur + heat_cost.max_eur

    diff_min = total_min - total_contracted
    diff_exp = total_exp - total_contracted
    diff_max = total_max - total_contracted

    def _pct(diff: float) -> float:
        return (diff / total_contracted * 100) if total_contracted else 0.0

    return CombinedReport(
        tenants=n,
        billing_months=billing_months,
        total_contracted=total_contracted,
        total_forecast_min=total_min,
        total_forecast_exp=total_exp,
        total_forecast_max=total_max,
        diff_min=diff_min,
        diff_exp=diff_exp,
        diff_max=diff_max,
        diff_pct_min=_pct(diff_min),
        diff_pct_exp=_pct(diff_exp),
        diff_pct_max=_pct(diff_max),
        # Per-month (WG total)
        total_contracted_pm=total_contracted / billing_months,
        total_min_pm=total_min / billing_months,
        total_exp_pm=total_exp / billing_months,
        total_max_pm=total_max / billing_months,
        diff_min_pm=diff_min / billing_months,
        diff_exp_pm=diff_exp / billing_months,
        diff_max_pm=diff_max / billing_months,
        # Per-tenant (annual)
        contracted_pt=total_contracted / n,
        min_pt=total_min / n,
        exp_pt=total_exp / n,
        max_pt=total_max / n,
        diff_min_pt=diff_min / n,
        diff_exp_pt=diff_exp / n,
        diff_max_pt=diff_max / n,
        # Per-tenant per-month
        contracted_ptpm=total_contracted / n / billing_months,
        min_ptpm=total_min / n / billing_months,
        exp_ptpm=total_exp / n / billing_months,
        max_ptpm=total_max / n / billing_months,
        diff_min_ptpm=diff_min / n / billing_months,
        diff_exp_ptpm=diff_exp / n / billing_months,
        diff_max_ptpm=diff_max / n / billing_months,
    )


def _build_reading_rows(readings: list[Reading]) -> list[ReadingRow]:
    """Build detailed reading rows with inter-reading deltas and daily rates."""
    rows: list[ReadingRow] = []
    for i, r in enumerate(readings):
        if i == 0:
            rows.append(
                ReadingRow(date=r.date, meter_value=r.value, delta_kwh=None, days_since_prev=None, daily_rate=None)
            )
        else:
            prev = readings[i - 1]
            delta = r.value - prev.value
            days = (r.date - prev.date).days
            rate = delta / days if days > 0 else None
            rows.append(
                ReadingRow(date=r.date, meter_value=r.value, delta_kwh=delta, days_since_prev=days, daily_rate=rate)
            )
    return rows


def build_report_data(
    config: Config,
    elec_forecast: ForecastResult,
    heat_forecast: ForecastResult,
    elec_cost: CostResult,
    heat_cost: CostResult,
    elec_readings: list[Reading],
    heat_readings: list[Reading],
    chart_path: Path,
) -> ReportData:
    """Build the complete ReportData from all computed forecasts and config.

    This is the single entry point for constructing the shared data structure
    consumed by both CLI printing and PDF report generation.
    """
    today = datetime.date.today()
    total_days = (config.billing_end - config.billing_start).days
    elapsed_days = max(0, (today - config.billing_start).days)
    progress_pct = min(100.0, elapsed_days / total_days * 100) if total_days > 0 else 0.0

    elec_report = _build_utility_report(
        name="Electricity",
        forecast=elec_forecast,
        cost=elec_cost,
        contracted_kwh=config.electricity.contracted_kwh,
        price_per_kwh=config.electricity.price_per_kwh,
        base_price_yearly=config.electricity.base_price_yearly,
        readings=elec_readings,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
    )

    heat_report = _build_utility_report(
        name="Heating (Fernwaerme)",
        forecast=heat_forecast,
        cost=heat_cost,
        contracted_kwh=config.heating.contracted_kwh,
        price_per_kwh=config.heating.price_per_kwh,
        base_price_yearly=config.heating.base_price_yearly,
        readings=heat_readings,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
    )

    combined = _build_combined_report(
        config=config,
        elec_cost=elec_cost,
        heat_cost=heat_cost,
        elec_contracted_total=elec_report.contracted_total_cost,
        heat_contracted_total=heat_report.contracted_total_cost,
    )

    return ReportData(
        billing_start=config.billing_start,
        billing_end=config.billing_end,
        today=today,
        tenants=config.tenants,
        elapsed_days=elapsed_days,
        total_days=total_days,
        progress_pct=progress_pct,
        electricity=elec_report,
        heating=heat_report,
        combined=combined,
        elec_reading_rows=_build_reading_rows(elec_readings),
        heat_reading_rows=_build_reading_rows(heat_readings),
        config=config,
        chart_path=chart_path,
        generated_at=datetime.datetime.now(),
    )
