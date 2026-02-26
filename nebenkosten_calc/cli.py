"""Command-line interface for Nebenkosten forecast.

Usage:
    python -m nebenkosten_calc [--config PATH] [--readings PATH] [--output PATH]
    nebenkosten-calc [--config PATH] [--readings PATH] [--output PATH]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tabulate import tabulate

from nebenkosten_calc import electricity, heating
from nebenkosten_calc.config import load_config
from nebenkosten_calc.forecast import compute_costs
from nebenkosten_calc.plot import save_plot
from nebenkosten_calc.readings import load_readings
from nebenkosten_calc.report import generate_report
from nebenkosten_calc.report_data import ReportData, UtilityReport, build_report_data

_DEFAULT_CONFIG = Path(__file__).parent.parent / "data" / "config.yaml"
_DEFAULT_READINGS = Path(__file__).parent.parent / "data" / "readings.yaml"
_DEFAULT_OUTPUT = Path("forecast.png")

_TABLE_FMT = "rounded_outline"


# -- Formatters ----------------------------------------------------------------


def _kwh(v: float) -> str:
    return f"{v:,.0f} kWh"


def _eur(v: float) -> str:
    return f"\u20ac {v:,.2f}"


def _diff_eur(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"{sign}\u20ac {v:,.2f}"


def _diff_kwh(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"{sign}{v:,.0f} kWh"


def _pct(v: float) -> str:
    sign = "+" if v > 0 else ""
    return f"({sign}{v:.1f} %)"


# -- Per-utility block ---------------------------------------------------------


def _print_utility_block(title: str, u: UtilityReport) -> None:
    print(f"\n  {title}")

    # -- Forecast section ------------------------------------------------------
    headers = ["Forecast", "Min", "Expected", "Max"]
    rows = [
        [
            f"  Current consumption  ({u.obs_date_range})",
            "",
            _kwh(u.forecast.observed_kwh),
            "",
        ],
        [
            "  Projected remainder (rest of year)",
            _kwh(u.projected_min_kwh),
            _kwh(u.forecast.projected_kwh),
            _kwh(u.projected_max_kwh),
        ],
        ["", "", "", ""],
        [
            "  Total forecast  (full year)",
            _kwh(u.forecast.min_kwh),
            _kwh(u.forecast.expected_kwh),
            _kwh(u.forecast.max_kwh),
        ],
        [
            "  Energy cost",
            _eur(u.forecast_energy_min),
            _eur(u.forecast_energy_exp),
            _eur(u.forecast_energy_max),
        ],
        ["  + Grundpreis (annual base fee)", "", _eur(u.base_price_yearly), ""],
        [
            "  Total cost  (energy + Grundpreis)",
            _eur(u.cost.min_eur),
            _eur(u.cost.expected_eur),
            _eur(u.cost.max_eur),
        ],
    ]
    print(tabulate(rows, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # -- Contracted section ----------------------------------------------------
    headers_c = ["Contracted  (what you pay for)", ""]
    rows_c = [
        ["  Contracted consumption", _kwh(u.contracted_kwh)],
        ["  Energy cost", _eur(u.contracted_energy_cost)],
        ["  + Grundpreis (annual base fee)", _eur(u.base_price_yearly)],
        ["  Total contracted cost", _eur(u.contracted_total_cost)],
    ]
    print(tabulate(rows_c, headers=headers_c, tablefmt=_TABLE_FMT, colalign=("left", "right")))

    # -- Difference section ----------------------------------------------------
    headers_d = ["Difference  (Forecast - Contracted)", "Min", "Expected", "Max"]
    rows_d = [
        [
            "  Consumption",
            _diff_kwh(u.diff_kwh_min),
            _diff_kwh(u.diff_kwh_exp),
            _diff_kwh(u.diff_kwh_max),
        ],
        [
            "  Cost",
            _diff_eur(u.diff_eur_min),
            _diff_eur(u.diff_eur_exp),
            _diff_eur(u.diff_eur_max),
        ],
        [
            "  Cost vs contracted  (%)",
            _pct(u.diff_pct_min),
            _pct(u.diff_pct_exp),
            _pct(u.diff_pct_max),
        ],
    ]
    print(tabulate(rows_d, headers=headers_d, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))


# -- Combined total block ------------------------------------------------------


def _print_combined_block(data: ReportData) -> None:
    c = data.combined
    n = c.tenants

    headers = ["", "Min", "Expected", "Max"]

    print("\n  COMBINED TOTAL  (Electricity + Heating)")

    # -- Overview --------------------------------------------------------------
    rows_overview: list[list[str]] = [
        [
            "  Total forecast cost  (full year)",
            _eur(c.total_forecast_min),
            _eur(c.total_forecast_exp),
            _eur(c.total_forecast_max),
        ],
        ["  Total contracted cost  (full year)", "", _eur(c.total_contracted), ""],
        ["", "", "", ""],
        [
            "  Difference  (Forecast - Contracted)",
            _diff_eur(c.diff_min),
            _diff_eur(c.diff_exp),
            _diff_eur(c.diff_max),
        ],
        [
            "  Difference  (%)",
            _pct(c.diff_pct_min),
            _pct(c.diff_pct_exp),
            _pct(c.diff_pct_max),
        ],
    ]
    print(tabulate(rows_overview, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # -- WG breakdown ----------------------------------------------------------
    print(f"\n  WG savings / surplus  ({n} people)")
    rows_wg: list[list[str]] = [
        ["  Per year  (WG total)", _diff_eur(c.diff_min), _diff_eur(c.diff_exp), _diff_eur(c.diff_max)],
        ["  Per month  (WG total)", _diff_eur(c.diff_min_pm), _diff_eur(c.diff_exp_pm), _diff_eur(c.diff_max_pm)],
        ["", "", "", ""],
        [
            "  Forecast per year  (WG)",
            _eur(c.total_forecast_min),
            _eur(c.total_forecast_exp),
            _eur(c.total_forecast_max),
        ],
        [
            "  Forecast per month  (WG)",
            _eur(c.total_min_pm),
            _eur(c.total_exp_pm),
            _eur(c.total_max_pm),
        ],
        ["  Contracted per year  (WG)", "", _eur(c.total_contracted), ""],
        ["  Contracted per month  (WG)", "", _eur(c.total_contracted_pm), ""],
    ]
    print(tabulate(rows_wg, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))

    # -- Per-tenant breakdown --------------------------------------------------
    print(f"\n  Per-tenant breakdown  (1 of {n} people, equal split)")
    rows_tenant: list[list[str]] = [
        ["  Savings / surplus per year", _diff_eur(c.diff_min_pt), _diff_eur(c.diff_exp_pt), _diff_eur(c.diff_max_pt)],
        [
            "  Savings / surplus per month",
            _diff_eur(c.diff_min_ptpm),
            _diff_eur(c.diff_exp_ptpm),
            _diff_eur(c.diff_max_ptpm),
        ],
        ["", "", "", ""],
        [
            "  Forecast per year",
            _eur(c.min_pt),
            _eur(c.exp_pt),
            _eur(c.max_pt),
        ],
        [
            "  Forecast per month",
            _eur(c.min_ptpm),
            _eur(c.exp_ptpm),
            _eur(c.max_ptpm),
        ],
        ["  Contracted per year", "", _eur(c.contracted_pt), ""],
        ["  Contracted per month", "", _eur(c.contracted_ptpm), ""],
    ]
    print(tabulate(rows_tenant, headers=headers, tablefmt=_TABLE_FMT, colalign=("left", "right", "right", "right")))


# -- Top-level print -----------------------------------------------------------


def _print_table(data: ReportData) -> None:
    print()
    print("=" * 62)
    print("  Nebenkosten Forecast")
    print("=" * 62)
    print(f"  Billing period : {data.billing_start}  ->  {data.billing_end}  (12 months)")
    print(
        f"  Today          : {data.today}  ({data.elapsed_days} / {data.total_days} days,  {data.progress_pct:.1f} % elapsed)"
    )
    print(f"  Tenants        : {data.tenants}")
    print("  Utilities      : Electricity  +  Heating (Fernw\u00e4rme)")
    print()
    print("  Columns show the uncertainty range of the full-year forecast.")
    print("  'Min' = optimistic (lower consumption), 'Max' = pessimistic.")
    print("  'Expected' is the central estimate based on observed daily rates.")
    print("  'Contracted' is what the annual bill assumes (no savings/surplus).")
    print("  Negative difference = savings vs contracted amount.")
    print("=" * 62)

    _print_utility_block(title="ELECTRICITY", u=data.electricity)
    _print_utility_block(title="HEATING  (Fernw\u00e4rme)", u=data.heating)
    _print_combined_block(data)

    print()
    print("=" * 62)
    print(f"  Chart saved  -> {data.chart_path}")
    report_path = data.chart_path.parent / (data.chart_path.stem + "_report.pdf")
    print(f"  Report saved -> {report_path}")
    print("=" * 62)
    print()


# -- Entry point ---------------------------------------------------------------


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

    data = build_report_data(
        config=config,
        elec_forecast=elec_forecast,
        heat_forecast=heat_forecast,
        elec_cost=elec_cost,
        heat_cost=heat_cost,
        elec_readings=readings.electricity,
        heat_readings=readings.heating,
        chart_path=chart_path,
    )

    # Generate PDF report
    report_path = chart_path.parent / (chart_path.stem + "_report.pdf")
    generate_report(data=data, output=report_path)

    _print_table(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
