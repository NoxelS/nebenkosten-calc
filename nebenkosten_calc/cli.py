"""Command-line interface for Nebenkosten forecast.

Usage:
    python -m nebenkosten_calc [--config PATH] [--readings PATH] [--output PATH]
    nebenkosten-calc [--config PATH] [--readings PATH] [--output PATH]
"""

from __future__ import annotations

import argparse
import datetime
import sys
from pathlib import Path

from tabulate import tabulate

from nebenkosten_calc import electricity, heating
from nebenkosten_calc.config import Config, load_config
from nebenkosten_calc.forecast import CostResult, ForecastResult, compute_costs
from nebenkosten_calc.plot import save_plot
from nebenkosten_calc.readings import Reading, load_readings

_DEFAULT_CONFIG = Path(__file__).parent.parent / "data" / "config.yaml"
_DEFAULT_READINGS = Path(__file__).parent.parent / "data" / "readings.yaml"
_DEFAULT_OUTPUT = Path("forecast.png")

_TABLE_FMT = "rounded_outline"


# ── Formatters ────────────────────────────────────────────────────────────────


def _kwh(v: float) -> str:
    return f"{v:,.0f} kWh"


def _eur(v: float) -> str:
    return f"€ {v:,.2f}"


def _diff_eur(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"{sign}€ {v:,.2f}"


def _diff_kwh(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"{sign}{v:,.0f} kWh"


def _pct(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"({sign}{v:.1f} %)"


# ── Helpers ───────────────────────────────────────────────────────────────────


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


def _days_elapsed(billing_start: datetime.date) -> int:
    today = datetime.date.today()
    return max(0, (today - billing_start).days)


def _billing_progress_pct(billing_start: datetime.date, billing_end: datetime.date) -> float:
    total = (billing_end - billing_start).days
    elapsed = _days_elapsed(billing_start)
    return min(100.0, elapsed / total * 100) if total > 0 else 0.0


# ── Per-utility block ─────────────────────────────────────────────────────────


def _print_utility_block(
    title: str,
    forecast: ForecastResult,
    cost: CostResult,
    contracted_kwh: float,
    price_per_kwh: float,
    base_price_yearly: float,
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
) -> None:
    contracted_energy_cost = contracted_kwh * price_per_kwh
    contracted_total_cost = contracted_energy_cost + base_price_yearly

    forecast_energy_min = cost.min_eur - base_price_yearly
    forecast_energy_exp = cost.expected_eur - base_price_yearly
    forecast_energy_max = cost.max_eur - base_price_yearly

    diff_kwh_min = forecast.min_kwh - contracted_kwh
    diff_kwh_exp = forecast.expected_kwh - contracted_kwh
    diff_kwh_max = forecast.max_kwh - contracted_kwh
    diff_eur_min = cost.min_eur - contracted_total_cost
    diff_eur_exp = cost.expected_eur - contracted_total_cost
    diff_eur_max = cost.max_eur - contracted_total_cost

    date_range = _obs_date_range(readings, billing_start, billing_end)

    print(f"\n  {title}")

    # ── Forecast section ──────────────────────────────────────────────────────
    headers = ["Forecast", "Min", "Expected", "Max"]
    rows = [
        [
            f"  Current consumption  ({date_range})",
            "",
            _kwh(forecast.observed_kwh),
            "",
        ],
        [
            "  Projected remainder (rest of year)",
            _kwh(forecast.min_kwh - forecast.observed_kwh),
            _kwh(forecast.projected_kwh),
            _kwh(forecast.max_kwh - forecast.observed_kwh),
        ],
        ["", "", "", ""],
        [
            "  Total forecast  (full year)",
            _kwh(forecast.min_kwh),
            _kwh(forecast.expected_kwh),
            _kwh(forecast.max_kwh),
        ],
        [
            "  Energy cost",
            _eur(forecast_energy_min),
            _eur(forecast_energy_exp),
            _eur(forecast_energy_max),
        ],
        ["  + Grundpreis (annual base fee)", "", _eur(base_price_yearly), ""],
        [
            "  Total cost  (energy + Grundpreis)",
            _eur(cost.min_eur),
            _eur(cost.expected_eur),
            _eur(cost.max_eur),
        ],
    ]
    print(tabulate(rows, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # ── Contracted section ────────────────────────────────────────────────────
    headers_c = ["Contracted  (what you pay for)", ""]
    rows_c = [
        ["  Contracted consumption", _kwh(contracted_kwh)],
        ["  Energy cost", _eur(contracted_energy_cost)],
        ["  + Grundpreis (annual base fee)", _eur(base_price_yearly)],
        ["  Total contracted cost", _eur(contracted_total_cost)],
    ]
    print(tabulate(rows_c, headers=headers_c, tablefmt=_TABLE_FMT, colalign=("left", "right")))

    # ── Difference section ────────────────────────────────────────────────────
    def _pct_of_contracted_eur(diff: float) -> str:
        return _pct(diff / contracted_total_cost * 100) if contracted_total_cost else ""

    headers_d = ["Difference  (Forecast - Contracted)", "Min", "Expected", "Max"]
    rows_d = [
        [
            "  Consumption",
            _diff_kwh(diff_kwh_min),
            _diff_kwh(diff_kwh_exp),
            _diff_kwh(diff_kwh_max),
        ],
        [
            "  Cost",
            _diff_eur(diff_eur_min),
            _diff_eur(diff_eur_exp),
            _diff_eur(diff_eur_max),
        ],
        [
            "  Cost vs contracted  (%)",
            _pct_of_contracted_eur(diff_eur_min),
            _pct_of_contracted_eur(diff_eur_exp),
            _pct_of_contracted_eur(diff_eur_max),
        ],
    ]
    print(tabulate(rows_d, headers=headers_d, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))


# ── Combined total block ──────────────────────────────────────────────────────


def _print_combined_block(
    config: Config,
    elec_cost: CostResult,
    heat_cost: CostResult,
) -> None:
    elec_contracted_total = (
        config.electricity.contracted_kwh * config.electricity.price_per_kwh + config.electricity.base_price_yearly
    )
    heat_contracted_total = (
        config.heating.contracted_kwh * config.heating.price_per_kwh + config.heating.base_price_yearly
    )
    total_contracted = elec_contracted_total + heat_contracted_total

    total_min = elec_cost.min_eur + heat_cost.min_eur
    total_exp = elec_cost.expected_eur + heat_cost.expected_eur
    total_max = elec_cost.max_eur + heat_cost.max_eur

    diff_min = total_min - total_contracted
    diff_exp = total_exp - total_contracted
    diff_max = total_max - total_contracted

    n = config.tenants
    billing_months = 12

    # Per-month figures (annual / 12)
    total_contracted_pm = total_contracted / billing_months
    total_min_pm = total_min / billing_months
    total_exp_pm = total_exp / billing_months
    total_max_pm = total_max / billing_months
    diff_min_pm = diff_min / billing_months
    diff_exp_pm = diff_exp / billing_months
    diff_max_pm = diff_max / billing_months

    # Per-tenant figures
    contracted_pt = total_contracted / n
    min_pt = total_min / n
    exp_pt = total_exp / n
    max_pt = total_max / n
    diff_min_pt = diff_min / n
    diff_exp_pt = diff_exp / n
    diff_max_pt = diff_max / n

    # Per-tenant per-month
    contracted_ptpm = total_contracted / n / billing_months
    min_ptpm = total_min / n / billing_months
    exp_ptpm = total_exp / n / billing_months
    max_ptpm = total_max / n / billing_months
    diff_min_ptpm = diff_min / n / billing_months
    diff_exp_ptpm = diff_exp / n / billing_months
    diff_max_ptpm = diff_max / n / billing_months

    def _pct_of_contracted(diff: float) -> str:
        return _pct(diff / total_contracted * 100) if total_contracted else ""

    print("\n  COMBINED TOTAL  (Electricity + Heating)")

    headers = ["", "Min", "Expected", "Max"]

    # ── Overview ──────────────────────────────────────────────────────────────
    rows_overview: list[list[str]] = [
        [
            "  Total forecast cost  (full year)",
            _eur(total_min),
            _eur(total_exp),
            _eur(total_max),
        ],
        ["  Total contracted cost  (full year)", "", _eur(total_contracted), ""],
        ["", "", "", ""],
        [
            "  Difference  (Forecast - Contracted)",
            _diff_eur(diff_min),
            _diff_eur(diff_exp),
            _diff_eur(diff_max),
        ],
        [
            "  Difference  (%)",
            _pct_of_contracted(diff_min),
            _pct_of_contracted(diff_exp),
            _pct_of_contracted(diff_max),
        ],
    ]
    print(tabulate(rows_overview, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # ── WG breakdown ─────────────────────────────────────────────────────────
    print(f"\n  WG savings / surplus  ({n} people)")
    rows_wg: list[list[str]] = [
        ["  Per year  (WG total)", _diff_eur(diff_min), _diff_eur(diff_exp), _diff_eur(diff_max)],
        ["  Per month  (WG total)", _diff_eur(diff_min_pm), _diff_eur(diff_exp_pm), _diff_eur(diff_max_pm)],
        ["", "", "", ""],
        [
            "  Forecast per year  (WG)",
            _eur(total_min),
            _eur(total_exp),
            _eur(total_max),
        ],
        [
            "  Forecast per month  (WG)",
            _eur(total_min_pm),
            _eur(total_exp_pm),
            _eur(total_max_pm),
        ],
        ["  Contracted per year  (WG)", "", _eur(total_contracted), ""],
        ["  Contracted per month  (WG)", "", _eur(total_contracted_pm), ""],
    ]
    print(tabulate(rows_wg, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # ── Per-tenant breakdown ──────────────────────────────────────────────────
    print(f"\n  Per-tenant breakdown  (1 of {n} people, equal split)")
    rows_tenant: list[list[str]] = [
        ["  Savings / surplus per year", _diff_eur(diff_min_pt), _diff_eur(diff_exp_pt), _diff_eur(diff_max_pt)],
        [
            "  Savings / surplus per month",
            _diff_eur(diff_min_ptpm),
            _diff_eur(diff_exp_ptpm),
            _diff_eur(diff_max_ptpm),
        ],
        ["", "", "", ""],
        [
            "  Forecast per year",
            _eur(min_pt),
            _eur(exp_pt),
            _eur(max_pt),
        ],
        [
            "  Forecast per month",
            _eur(min_ptpm),
            _eur(exp_ptpm),
            _eur(max_ptpm),
        ],
        ["  Contracted per year", "", _eur(contracted_pt), ""],
        ["  Contracted per month", "", _eur(contracted_ptpm), ""],
    ]
    print(tabulate(rows_tenant, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))


# ── Top-level print ───────────────────────────────────────────────────────────


def _print_table(
    config: Config,
    elec_forecast: ForecastResult,
    heat_forecast: ForecastResult,
    elec_cost: CostResult,
    heat_cost: CostResult,
    elec_readings: list[Reading],
    heat_readings: list[Reading],
    chart_path: Path,
) -> None:
    today = datetime.date.today()
    progress = _billing_progress_pct(config.billing_start, config.billing_end)
    elapsed_days = _days_elapsed(config.billing_start)
    total_days = (config.billing_end - config.billing_start).days

    print()
    print("=" * 62)
    print("  Nebenkosten Forecast")
    print("=" * 62)
    print(f"  Billing period : {config.billing_start}  ->  {config.billing_end}  (12 months)")
    print(f"  Today          : {today}  ({elapsed_days} / {total_days} days,  {progress:.1f} % elapsed)")
    print(f"  Tenants        : {config.tenants}")
    print("  Utilities      : Electricity  +  Heating (Fernwärme)")
    print()
    print("  Columns show the uncertainty range of the full-year forecast.")
    print("  'Min' = optimistic (lower consumption), 'Max' = pessimistic.")
    print("  'Expected' is the central estimate based on observed daily rates.")
    print("  'Contracted' is what the annual bill assumes (no savings/surplus).")
    print("  Negative difference = savings vs contracted amount.")
    print("=" * 62)

    _print_utility_block(
        title="ELECTRICITY",
        forecast=elec_forecast,
        cost=elec_cost,
        contracted_kwh=config.electricity.contracted_kwh,
        price_per_kwh=config.electricity.price_per_kwh,
        base_price_yearly=config.electricity.base_price_yearly,
        readings=elec_readings,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
    )
    _print_utility_block(
        title="HEATING  (Fernwärme)",
        forecast=heat_forecast,
        cost=heat_cost,
        contracted_kwh=config.heating.contracted_kwh,
        price_per_kwh=config.heating.price_per_kwh,
        base_price_yearly=config.heating.base_price_yearly,
        readings=heat_readings,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
    )

    _print_combined_block(config, elec_cost, heat_cost)

    print()
    print("=" * 62)
    print(f"  Chart saved -> {chart_path}")
    print("=" * 62)
    print()


# ── Entry point ───────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nebenkosten-calc",
        description="Calculate and forecast Nebenkosten for heating and electricity.",
    )
    parser.add_argument("--config", type=Path, default=_DEFAULT_CONFIG, help="Path to config.yaml")
    parser.add_argument("--readings", type=Path, default=_DEFAULT_READINGS, help="Path to readings.yaml")
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT, help="Output path for forecast PNG chart")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading config: {exc}", file=sys.stderr)
        return 1

    try:
        readings = load_readings(args.readings)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading readings: {exc}", file=sys.stderr)
        return 1

    elec_forecast = electricity.extrapolate(
        readings=readings.electricity,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
        variance_floor_pct=config.electricity.variance_floor_pct,
        boiler_fraction_min=config.electricity.boiler_fraction_min,
        boiler_fraction_avg=config.electricity.boiler_fraction_avg,
        boiler_fraction_max=config.electricity.boiler_fraction_max,
        electricity_weights=config.electricity_weights,
    )

    heat_forecast = heating.extrapolate(
        readings=readings.heating,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
        hdd_weights=config.hdd_weights,
        variance_floor_pct=config.heating.variance_floor_pct,
    )

    elec_cost = compute_costs(
        forecast=elec_forecast,
        price_per_kwh=config.electricity.price_per_kwh,
        base_price_yearly=config.electricity.base_price_yearly,
        tenants=config.tenants,
    )

    heat_cost = compute_costs(
        forecast=heat_forecast,
        price_per_kwh=config.heating.price_per_kwh,
        base_price_yearly=config.heating.base_price_yearly,
        tenants=config.tenants,
    )

    chart_path = save_plot(
        elec_forecast=elec_forecast,
        heat_forecast=heat_forecast,
        elec_readings=readings.electricity,
        heat_readings=readings.heating,
        billing_start=config.billing_start,
        billing_end=config.billing_end,
        elec_contracted_kwh=config.electricity.contracted_kwh,
        heat_contracted_kwh=config.heating.contracted_kwh,
        hdd_weights=config.hdd_weights,
        electricity_weights=config.electricity_weights,
        cold_water_temps=config.cold_water_temps,
        output_path=args.output,
    )

    _print_table(
        config,
        elec_forecast,
        heat_forecast,
        elec_cost,
        heat_cost,
        readings.electricity,
        readings.heating,
        chart_path,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
