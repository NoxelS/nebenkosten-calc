"""Matplotlib chart generation for the Nebenkosten forecast.

Produces a two-subplot figure:
- Top: Electricity (kWh) -- seasonal observed + projected + shaded band + contracted line
        secondary right y-axis: monthly cold-water temperature bars
- Bottom: Heating (kWh) -- HDD-shaped observed + projected + contracted line
        secondary right y-axis: monthly HDD weight bars

The chart is saved as both PNG and PDF.
"""

from __future__ import annotations

import calendar
import datetime
from collections import defaultdict
from pathlib import Path

import matplotlib.colors as mcolors
import matplotlib.dates as mdates
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np

from nebenkosten_calc.forecast import ForecastResult
from nebenkosten_calc.readings import Reading

_COLOUR_OBSERVED = "#2196F3"  # blue
_COLOUR_PROJECTED = "#FF9800"  # amber
_COLOUR_TODAY = "#9E9E9E"  # grey
_COLOUR_CONTRACTED = "#E53935"  # red
_COLOUR_HDD = "#78909C"  # blue-grey for HDD bars
_COLOUR_COLD_WATER = "#00ACC1"  # cyan for cold-water temperature bars
_COLOUR_BILLING = "#7E57C2"  # muted purple for billing period boundaries

# Seasonal background gradient colours (very subtle)
_GRADIENT_WINTER = "#d6e8f7"  # very pale blue
_GRADIENT_SUMMER = "#fde8d0"  # very pale orange


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _month_boundaries(start: datetime.date, end: datetime.date) -> list[tuple[int, int]]:
    """Return ordered (year, month) pairs for every month overlapping [start, end)."""
    months: list[tuple[int, int]] = []
    cur = start.replace(day=1)
    end_m = end.replace(day=1)
    while cur <= end_m:
        months.append((cur.year, cur.month))
        cur = cur.replace(month=cur.month + 1) if cur.month < 12 else cur.replace(year=cur.year + 1, month=1)
    return months


def _next_month_start(year: int, month: int) -> datetime.date:
    return datetime.date(year + 1, 1, 1) if month == 12 else datetime.date(year, month + 1, 1)


# ---------------------------------------------------------------------------
# Seasonal background gradient
# ---------------------------------------------------------------------------


def _paint_seasonal_gradient(
    ax: plt.Axes,  # type: ignore[name-defined]
) -> None:
    """Paint a very subtle winter-blue to summer-orange gradient behind a subplot.

    Renders a seasonal colour gradient directly on the given axes using imshow,
    spanning the full visible x-axis range.  Saves and restores axis limits so
    the gradient does not alter the visible range.

    Winter months (Dec-Feb) shade bluish; summer months (Jun-Aug) shade orangeish.
    """
    xlim = ax.get_xlim()
    ylim = ax.get_ylim()
    x0_num, x1_num = xlim

    # Convert matplotlib date numbers to datetime.date for day-of-year calc
    plot_start = mdates.num2date(x0_num).date()
    plot_end = mdates.num2date(x1_num).date()
    n_days = (plot_end - plot_start).days
    if n_days <= 0:
        return

    summer_peak_doy = 196  # approx mid-July
    intensities = np.zeros(n_days)
    for i in range(n_days):
        day = plot_start + datetime.timedelta(days=i)
        doy = day.timetuple().tm_yday
        intensities[i] = 0.5 * (1.0 + np.cos(2.0 * np.pi * (doy - summer_peak_doy) / 365.25))

    cmap = mcolors.LinearSegmentedColormap.from_list("season", [_GRADIENT_WINTER, _GRADIENT_SUMMER])
    gradient = intensities.reshape(1, -1)

    y0, y1 = ylim
    ax.imshow(
        gradient,
        aspect="auto",
        cmap=cmap,
        vmin=0,
        vmax=1,
        extent=[x0_num, x1_num, y0, y1],
        alpha=0.22,
        zorder=-10,
        interpolation="bilinear",
    )
    # Restore limits -- imshow can alter them
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)


# ---------------------------------------------------------------------------
# Methodology text
# ---------------------------------------------------------------------------

_ELEC_METHODOLOGY = (
    "Electricity forecast methodology:\n"
    "Daily consumption rate is computed from consecutive meter readings. "
    "The rate is split into a flat base component (lighting, appliances) "
    "and a seasonal boiler component (water heating). The boiler share is "
    "projected using monthly cold-water inlet temperatures: colder water in "
    "winter requires more energy, producing a seasonal curve. Three boiler-"
    "fraction scenarios (min/avg/max) create independent projection centres. "
    "Rate uncertainty (+/-20% floor) scales linearly with remaining days. "
    "The min/max band combines the lowest/highest projection centre with "
    "the rate spread."
)

_HEAT_METHODOLOGY = (
    "Heating (Fernwaerme) forecast methodology:\n"
    "Observed consumption is distributed across months proportionally to "
    "Heating Degree Day (HDD) weights (DWD/VDI 3807). An HDD-normalised "
    "rate (kWh per unit HDD weight per day) is derived from the observed "
    "data. Remaining months are projected using their HDD weight times the "
    "mean rate. Uncertainty (+/-20% floor on the normalised rate) accumulates "
    "linearly across the remaining heated months, producing a wider band "
    "for projections further into the future."
)


# ---------------------------------------------------------------------------
# Electricity curves (electricity-weight-shaped, mirrors HDD logic)
# ---------------------------------------------------------------------------


def _build_elec_observed_curve(
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
    electricity_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[datetime.date], list[float]]:
    """Build electricity-weight-interpolated observed curve.

    Distributes the kWh between every consecutive pair of readings
    proportionally to electricity_weights (same logic as HDD observed curve).

    Returns:
        elec_dates, elec_values  -- cumulative seasonal curve (sampled at month boundaries)
        dot_dates, dot_values    -- raw reading positions for overlay dots
    """
    all_in_period = [r for r in readings if billing_start <= r.date < billing_end]
    pre = [r for r in readings if r.date < billing_start]
    anchor = pre[-1] if pre else None

    relevant = ([anchor] if anchor else []) + all_in_period

    if anchor:
        ref_value = anchor.value
        ref_date = anchor.date
    elif all_in_period:
        ref_value = all_in_period[0].value
        ref_date = all_in_period[0].date
    else:
        return [billing_start], [0.0], [], []

    month_kwh: dict[tuple[int, int], float] = defaultdict(float)
    for i in range(1, len(relevant)):
        r0, r1 = relevant[i - 1], relevant[i]
        interval_kwh = r1.value - r0.value
        weights = _hdd_month_weights(r0.date, r1.date, electricity_weights)
        total_w = sum(weights.values())
        if total_w == 0:
            continue
        for ym, w in weights.items():
            month_kwh[ym] += interval_kwh * w / total_w

    elec_dates: list[datetime.date] = [ref_date]
    elec_values: list[float] = [0.0]
    cumulative = 0.0

    last_obs = all_in_period[-1].date if all_in_period else ref_date
    for ym in sorted(month_kwh.keys()):
        year, month = ym
        month_end = _next_month_start(year, month)
        point_date = min(month_end, last_obs)
        cumulative += month_kwh[ym]
        elec_dates.append(point_date)
        elec_values.append(cumulative)

    dot_dates = [r.date for r in all_in_period]
    dot_values = [r.value - ref_value for r in all_in_period]

    return elec_dates, elec_values, dot_dates, dot_values


def _build_elec_projected_curve(
    last_obs_date: datetime.date,
    last_obs_value: float,
    billing_end: datetime.date,
    projected_expected: float,
    projected_min_delta: float,
    projected_max_delta: float,
    electricity_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[float], list[float]]:
    """Build electricity-weight-shaped projected curve.

    Distributes projected kWh across remaining months according to
    electricity_weights, producing expected / min / max cumulative curves.

    Returns:
        dates, expected_values, min_values, max_values
    """
    weights = _hdd_month_weights(last_obs_date, billing_end, electricity_weights)
    total_w = sum(weights.values())

    dates: list[datetime.date] = [last_obs_date]
    exp_vals: list[float] = [last_obs_value]
    min_vals: list[float] = [last_obs_value]
    max_vals: list[float] = [last_obs_value]

    if total_w == 0:
        dates.append(billing_end)
        exp_vals.append(last_obs_value + projected_expected)
        min_vals.append(last_obs_value + projected_min_delta)
        max_vals.append(last_obs_value + projected_max_delta)
        return dates, exp_vals, min_vals, max_vals

    cum_exp = last_obs_value
    cum_min = last_obs_value
    cum_max = last_obs_value

    for ym in sorted(weights.keys()):
        year, month = ym
        frac = weights[ym] / total_w
        month_end = _next_month_start(year, month)
        point_date = min(month_end, billing_end)

        cum_exp += projected_expected * frac
        cum_min += projected_min_delta * frac
        cum_max += projected_max_delta * frac

        dates.append(point_date)
        exp_vals.append(cum_exp)
        min_vals.append(cum_min)
        max_vals.append(cum_max)

    return dates, exp_vals, min_vals, max_vals


def _build_elec_contracted_curve(
    contracted_kwh: float,
    billing_start: datetime.date,
    billing_end: datetime.date,
    electricity_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float]]:
    """Build a cumulative contracted curve shaped by electricity weights.

    Distributes contracted_kwh across billing months proportionally to their
    electricity weight x days-in-month, accumulating into a step-curve sampled
    at each month boundary.
    """
    weights = _hdd_month_weights(billing_start, billing_end, electricity_weights)
    total_weight = sum(weights.values())

    if total_weight == 0:
        return [billing_start, billing_end], [0.0, 0.0]

    dates: list[datetime.date] = [billing_start]
    values: list[float] = [0.0]
    cumulative = 0.0

    for ym in sorted(weights.keys()):
        year, month = ym
        cumulative += contracted_kwh * weights[ym] / total_weight
        month_end = _next_month_start(year, month)
        point_date = min(month_end, billing_end)
        dates.append(point_date)
        values.append(cumulative)

    return dates, values


# ---------------------------------------------------------------------------
# Heating curves (HDD-shaped)
# ---------------------------------------------------------------------------


def _hdd_month_weights(
    start: datetime.date,
    end: datetime.date,
    hdd_weights: dict[int, float],
) -> dict[tuple[int, int], float]:
    """Return proportional HDD weight for each month in [start, end), clipped by partial coverage.

    The weight for a month is  hdd_weights[month] * (covered_days / days_in_month).
    Caller is responsible for normalising if needed.
    """
    result: dict[tuple[int, int], float] = {}
    for year, month in _month_boundaries(start, end):
        dim = _days_in_month(year, month)
        ms = datetime.date(year, month, 1)
        me = _next_month_start(year, month)
        eff_start = max(ms, start)
        eff_end = min(me, end)
        if eff_end <= eff_start:
            continue
        covered = (eff_end - eff_start).days
        result[(year, month)] = hdd_weights[month] * covered / dim
    return result


def _build_hdd_observed_curve(
    readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
    hdd_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[datetime.date], list[float]]:
    """Build HDD-interpolated observed curve for heating.

    Distributes the kWh between every consecutive pair of readings
    proportionally to HDD weights, then accumulates month-by-month.

    Returns:
        hdd_dates, hdd_values  — cumulative HDD curve (sampled at month boundaries)
        dot_dates, dot_values  — raw reading positions for overlay dots
    """
    all_in_period = [r for r in readings if billing_start <= r.date < billing_end]
    pre = [r for r in readings if r.date < billing_start]
    anchor = pre[-1] if pre else None

    # Build the set of readings relevant to the observed window
    relevant = ([anchor] if anchor else []) + all_in_period

    # Reference zero: anchor value if present, else first period reading
    if anchor:
        ref_value = anchor.value
        ref_date = anchor.date
    elif all_in_period:
        ref_value = all_in_period[0].value
        ref_date = all_in_period[0].date
    else:
        return [billing_start], [0.0], [], []

    # Distribute kWh between each consecutive pair by HDD weight
    month_kwh: dict[tuple[int, int], float] = defaultdict(float)
    for i in range(1, len(relevant)):
        r0, r1 = relevant[i - 1], relevant[i]
        interval_kwh = r1.value - r0.value
        weights = _hdd_month_weights(r0.date, r1.date, hdd_weights)
        total_w = sum(weights.values())
        if total_w == 0:
            continue
        for ym, w in weights.items():
            month_kwh[ym] += interval_kwh * w / total_w

    # Accumulate into a cumulative curve sampled at each month-end boundary
    hdd_dates: list[datetime.date] = [ref_date]
    hdd_values: list[float] = [0.0]
    cumulative = 0.0

    # Only include months that fall within [ref_date, last observed reading]
    last_obs = all_in_period[-1].date if all_in_period else ref_date
    for ym in sorted(month_kwh.keys()):
        year, month = ym
        month_end = _next_month_start(year, month)
        point_date = min(month_end, last_obs)
        cumulative += month_kwh[ym]
        hdd_dates.append(point_date)
        hdd_values.append(cumulative)

    # Raw reading dots (relative to ref_value)
    dot_dates = [r.date for r in all_in_period]
    dot_values = [r.value - ref_value for r in all_in_period]

    return hdd_dates, hdd_values, dot_dates, dot_values


def _build_hdd_projected_curve(
    last_obs_date: datetime.date,
    last_obs_value: float,
    billing_end: datetime.date,
    projected_expected: float,
    projected_min_delta: float,
    projected_max_delta: float,
    hdd_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[float], list[float]]:
    """Build HDD-shaped projected curve for heating.

    Distributes projected kWh across remaining months according to HDD weights,
    producing expected / min / max cumulative curves.

    Returns:
        dates, expected_values, min_values, max_values
    """
    weights = _hdd_month_weights(last_obs_date, billing_end, hdd_weights)
    total_w = sum(weights.values())

    dates: list[datetime.date] = [last_obs_date]
    exp_vals: list[float] = [last_obs_value]
    min_vals: list[float] = [last_obs_value]
    max_vals: list[float] = [last_obs_value]

    if total_w == 0:
        dates.append(billing_end)
        exp_vals.append(last_obs_value + projected_expected)
        min_vals.append(last_obs_value + projected_min_delta)
        max_vals.append(last_obs_value + projected_max_delta)
        return dates, exp_vals, min_vals, max_vals

    cum_exp = last_obs_value
    cum_min = last_obs_value
    cum_max = last_obs_value

    for ym in sorted(weights.keys()):
        year, month = ym
        frac = weights[ym] / total_w
        month_end = _next_month_start(year, month)
        point_date = min(month_end, billing_end)

        cum_exp += projected_expected * frac
        cum_min += projected_min_delta * frac
        cum_max += projected_max_delta * frac

        dates.append(point_date)
        exp_vals.append(cum_exp)
        min_vals.append(cum_min)
        max_vals.append(cum_max)

    return dates, exp_vals, min_vals, max_vals


def _build_hdd_contracted_curve(
    contracted_kwh: float,
    billing_start: datetime.date,
    billing_end: datetime.date,
    hdd_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float]]:
    """Build a cumulative contracted curve shaped by HDD weights (for heating).

    Distributes contracted_kwh across billing months proportionally to their
    HDD weight x days-in-month, accumulating into a step-curve sampled at each
    month boundary.
    """
    weights = _hdd_month_weights(billing_start, billing_end, hdd_weights)
    total_weight = sum(weights.values())

    if total_weight == 0:
        return [billing_start, billing_end], [0.0, 0.0]

    dates: list[datetime.date] = [billing_start]
    values: list[float] = [0.0]
    cumulative = 0.0

    for ym in sorted(weights.keys()):
        year, month = ym
        cumulative += contracted_kwh * weights[ym] / total_weight
        month_end = _next_month_start(year, month)
        point_date = min(month_end, billing_end)
        dates.append(point_date)
        values.append(cumulative)

    return dates, values


# ---------------------------------------------------------------------------
# HDD bar series (for secondary y-axis on heating subplot)
# ---------------------------------------------------------------------------


def _build_hdd_bar_series(
    billing_start: datetime.date,
    billing_end: datetime.date,
    hdd_weights: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[float]]:
    """Return bar centres, bar widths (days), and HDD weight values for each month in the billing period.

    Each bar is centred on the middle of the calendar month and has a width equal to the number
    of days in that month.  The value is the normalised HDD weight for that month (0-1 scale,
    already normalised in config so the annual sum equals 1.0).

    Returns:
        centres  — mid-month datetime.date for each bar
        widths   — width of each bar in days (float, for matplotlib)
        values   — HDD weight (normalised, sums to 1.0 across the year)
    """
    centres: list[datetime.date] = []
    widths: list[float] = []
    values: list[float] = []

    for year, month in _month_boundaries(billing_start, billing_end):
        ms = datetime.date(year, month, 1)
        me = _next_month_start(year, month)
        # Skip months completely outside the billing window
        eff_start = max(ms, billing_start)
        eff_end = min(me, billing_end)
        if eff_end <= eff_start:
            continue
        dim = _days_in_month(year, month)
        mid = ms + datetime.timedelta(days=dim // 2)
        centres.append(mid)
        widths.append(float(dim) * 0.8)  # 80 % of month width for spacing
        values.append(hdd_weights[month])

    return centres, widths, values


# ---------------------------------------------------------------------------
# Cold-water temperature bar series (for secondary y-axis on electricity subplot)
# ---------------------------------------------------------------------------


def _build_cold_water_bar_series(
    billing_start: datetime.date,
    billing_end: datetime.date,
    cold_water_temps: dict[int, float],
) -> tuple[list[datetime.date], list[float], list[float]]:
    """Return bar centres, bar widths (days), and cold-water temperatures for each billing month.

    Each bar is centred on the middle of the calendar month and has a width equal
    to the number of days in that month.  The value is the cold-water inlet
    temperature in degrees Celsius for that month.

    Returns:
        centres  -- mid-month datetime.date for each bar
        widths   -- width of each bar in days (float, for matplotlib)
        values   -- cold-water temperature in degC
    """
    centres: list[datetime.date] = []
    widths: list[float] = []
    values: list[float] = []

    for year, month in _month_boundaries(billing_start, billing_end):
        ms = datetime.date(year, month, 1)
        me = _next_month_start(year, month)
        eff_start = max(ms, billing_start)
        eff_end = min(me, billing_end)
        if eff_end <= eff_start:
            continue
        dim = _days_in_month(year, month)
        mid = ms + datetime.timedelta(days=dim // 2)
        centres.append(mid)
        widths.append(float(dim) * 0.8)
        values.append(cold_water_temps[month])

    return centres, widths, values


# ---------------------------------------------------------------------------
# Main plot entry point
# ---------------------------------------------------------------------------


def save_plot(
    elec_forecast: ForecastResult,
    heat_forecast: ForecastResult,
    elec_readings: list[Reading],
    heat_readings: list[Reading],
    billing_start: datetime.date,
    billing_end: datetime.date,
    elec_contracted_kwh: float,
    heat_contracted_kwh: float,
    hdd_weights: dict[int, float],
    electricity_weights: dict[int, float],
    cold_water_temps: dict[int, float],
    output_path: str | Path = "forecast.png",
) -> Path:
    """Generate and save the forecast chart as PNG and PDF.

    Args:
        elec_forecast: Electricity forecast result.
        heat_forecast: Heating forecast result.
        elec_readings: Raw electricity readings.
        heat_readings: Raw heating readings.
        billing_start: Start of billing period.
        billing_end: End of billing period (exclusive).
        elec_contracted_kwh: Full-year electricity consumption currently billed for.
        heat_contracted_kwh: Full-year heating consumption currently billed for.
        hdd_weights: Normalised monthly HDD weights for the heating curves.
        electricity_weights: Normalised monthly electricity (boiler) weights for the electricity curves.
        cold_water_temps: Monthly cold-water inlet temperatures in degC for the secondary axis bars.
        output_path: Where to save the PNG (a matching PDF is saved alongside it).

    Returns:
        Resolved path to the saved PNG.
    """
    # ── Global font: Arial ──────────────────────────────────────────────────
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Arial", "Helvetica", "DejaVu Sans"]

    fig, axes = plt.subplots(2, 1, figsize=(14, 14), sharex=False)
    fig.suptitle(
        f"Nebenkosten Forecast  {billing_start}  ->  {billing_end - datetime.timedelta(days=1)}",
        fontsize=14,
        fontweight="bold",
        y=0.97,
    )

    today = datetime.date.today()

    # -- Electricity subplot (electricity-weight-shaped) ----------------------
    ax_e = axes[0]
    elec_contracted_dates, elec_contracted_values = _build_elec_contracted_curve(
        elec_contracted_kwh, billing_start, billing_end, electricity_weights
    )
    elec_obs_dates, elec_obs_values, elec_dot_dates, elec_dot_values = _build_elec_observed_curve(
        elec_readings, billing_start, billing_end, electricity_weights
    )

    last_elec_obs_date = elec_obs_dates[-1] if elec_obs_dates else billing_start
    last_elec_obs_value = elec_obs_values[-1] if elec_obs_values else 0.0

    elec_proj_min_delta = elec_forecast.min_kwh - elec_forecast.observed_kwh
    elec_proj_max_delta = elec_forecast.max_kwh - elec_forecast.observed_kwh

    proj_dates_e, proj_exp_e, proj_min_e, proj_max_e = _build_elec_projected_curve(
        last_obs_date=last_elec_obs_date,
        last_obs_value=last_elec_obs_value,
        billing_end=billing_end,
        projected_expected=elec_forecast.projected_kwh,
        projected_min_delta=elec_proj_min_delta,
        projected_max_delta=elec_proj_max_delta,
        electricity_weights=electricity_weights,
    )

    ax_e.plot_date(
        [mdates.date2num(d) for d in elec_contracted_dates],
        elec_contracted_values,
        fmt="-.",
        color=_COLOUR_CONTRACTED,
        linewidth=1.5,
        label=f"Contracted ({elec_contracted_values[-1]:,.0f} kWh)",
    )
    ax_e.plot_date(
        [mdates.date2num(d) for d in elec_obs_dates],
        elec_obs_values,
        fmt="-",
        color=_COLOUR_OBSERVED,
        linewidth=2,
        label="Observed (seasonal)",
    )
    if elec_dot_dates:
        ax_e.plot_date(
            [mdates.date2num(d) for d in elec_dot_dates],
            elec_dot_values,
            fmt="o",
            color=_COLOUR_OBSERVED,
            markersize=5,
            label="Actual readings",
        )
    proj_x_e = [mdates.date2num(d) for d in proj_dates_e]
    ax_e.fill_between(proj_x_e, proj_min_e, proj_max_e, color=_COLOUR_PROJECTED, alpha=0.25, label="Projected range")
    ax_e.plot_date(
        proj_x_e,
        proj_exp_e,
        fmt="--",
        color=_COLOUR_PROJECTED,
        linewidth=2,
        label="Projected (expected)",
    )
    if billing_start <= today < billing_end:
        ax_e.axvline(mdates.date2num(today), color=_COLOUR_TODAY, linestyle=":", linewidth=1.5, label="Today")
    ax_e.axvline(
        mdates.date2num(billing_start),
        color=_COLOUR_BILLING,
        linestyle="--",
        linewidth=1.2,
        alpha=0.7,
        label=f"Contract start ({billing_start})",
    )
    ax_e.axvline(
        mdates.date2num(billing_end),
        color=_COLOUR_BILLING,
        linestyle="--",
        linewidth=1.2,
        alpha=0.7,
        label=f"Billing date ({billing_end})",
    )

    ax_e.set_title("Electricity  -- seasonal (electricity-weight-shaped)", fontsize=11)
    ax_e.set_ylabel("Cumulative (kWh)")
    ax_e.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax_e.xaxis.set_major_locator(mdates.MonthLocator())
    ax_e.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax_e.grid(axis="y", alpha=0.4)
    ax_e.grid(axis="x", alpha=0.2)
    plt.setp(ax_e.xaxis.get_majorticklabels(), rotation=30, ha="right")

    # -- Cold-water secondary y-axis (right) on electricity subplot ----------
    cw_centres, cw_widths, cw_values = _build_cold_water_bar_series(billing_start, billing_end, cold_water_temps)
    ax_cw = ax_e.twinx()
    ax_cw.bar(
        [mdates.date2num(c) for c in cw_centres],
        cw_values,
        width=cw_widths,
        color=_COLOUR_COLD_WATER,
        alpha=0.18,
        zorder=0,
    )
    ax_cw.set_ylabel("Cold water temp (degC)", fontsize=9, color=_COLOUR_COLD_WATER)
    ax_cw.tick_params(axis="y", labelcolor=_COLOUR_COLD_WATER, labelsize=8)
    ax_cw.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}"))
    ax_cw.set_zorder(ax_e.get_zorder() - 1)
    ax_e.set_facecolor("none")
    ax_cw.set_facecolor("none")

    # -- Electricity legend (outside, below subplot) -------------------------
    cw_proxy = mpatches.Patch(color=_COLOUR_COLD_WATER, alpha=0.4, label="Cold water temp (monthly)")
    elec_handles, elec_labels = ax_e.get_legend_handles_labels()
    ax_e.legend(
        handles=[*elec_handles, cw_proxy],
        labels=[*elec_labels, "Cold water temp (monthly)"],
        fontsize=8,
        loc="upper left",
        bbox_to_anchor=(0.0, -0.18),
        ncol=4,
        borderaxespad=0,
        frameon=True,
    )

    # ── Heating subplot (HDD-shaped) ─────────────────────────────────────────
    ax_h = axes[1]
    heat_contracted_dates, heat_contracted_values = _build_hdd_contracted_curve(
        heat_contracted_kwh, billing_start, billing_end, hdd_weights
    )

    hdd_obs_dates, hdd_obs_values, dot_dates, dot_values = _build_hdd_observed_curve(
        heat_readings, billing_start, billing_end, hdd_weights
    )

    # Last point of HDD observed curve is the handoff to the projected curve
    last_obs_date = hdd_obs_dates[-1] if hdd_obs_dates else billing_start
    last_obs_value = hdd_obs_values[-1] if hdd_obs_values else 0.0

    proj_min_delta = heat_forecast.min_kwh - heat_forecast.observed_kwh
    proj_max_delta = heat_forecast.max_kwh - heat_forecast.observed_kwh

    proj_dates_h, proj_exp_h, proj_min_h, proj_max_h = _build_hdd_projected_curve(
        last_obs_date=last_obs_date,
        last_obs_value=last_obs_value,
        billing_end=billing_end,
        projected_expected=heat_forecast.projected_kwh,
        projected_min_delta=proj_min_delta,
        projected_max_delta=proj_max_delta,
        hdd_weights=hdd_weights,
    )

    ax_h.plot_date(
        [mdates.date2num(d) for d in heat_contracted_dates],
        heat_contracted_values,
        fmt="-.",
        color=_COLOUR_CONTRACTED,
        linewidth=1.5,
        label=f"Contracted ({heat_contracted_values[-1]:,.0f} kWh)",
    )
    ax_h.plot_date(
        [mdates.date2num(d) for d in hdd_obs_dates],
        hdd_obs_values,
        fmt="-",
        color=_COLOUR_OBSERVED,
        linewidth=2,
        label="Observed (HDD-interpolated)",
    )
    if dot_dates:
        ax_h.plot_date(
            [mdates.date2num(d) for d in dot_dates],
            dot_values,
            fmt="o",
            color=_COLOUR_OBSERVED,
            markersize=6,
            label="Actual readings",
        )
    proj_x_h = [mdates.date2num(d) for d in proj_dates_h]
    ax_h.fill_between(proj_x_h, proj_min_h, proj_max_h, color=_COLOUR_PROJECTED, alpha=0.25, label="Projected range")
    ax_h.plot_date(
        proj_x_h,
        proj_exp_h,
        fmt="--",
        color=_COLOUR_PROJECTED,
        linewidth=2,
        label="Projected (expected)",
    )
    if billing_start <= today < billing_end:
        ax_h.axvline(mdates.date2num(today), color=_COLOUR_TODAY, linestyle=":", linewidth=1.5, label="Today")
    ax_h.axvline(
        mdates.date2num(billing_start),
        color=_COLOUR_BILLING,
        linestyle="--",
        linewidth=1.2,
        alpha=0.7,
        label=f"Contract start ({billing_start})",
    )
    ax_h.axvline(
        mdates.date2num(billing_end),
        color=_COLOUR_BILLING,
        linestyle="--",
        linewidth=1.2,
        alpha=0.7,
        label=f"Billing date ({billing_end})",
    )

    ax_h.set_title("Heating (Fernwärme)  — HDD-weighted", fontsize=11)
    ax_h.set_ylabel("Cumulative (kWh)")
    ax_h.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax_h.xaxis.set_major_locator(mdates.MonthLocator())
    ax_h.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax_h.grid(axis="y", alpha=0.4)
    ax_h.grid(axis="x", alpha=0.2)
    plt.setp(ax_h.xaxis.get_majorticklabels(), rotation=30, ha="right")

    # ── HDD secondary y-axis (right) ────────────────────────────────────────
    hdd_centres, hdd_widths, hdd_values = _build_hdd_bar_series(billing_start, billing_end, hdd_weights)
    ax_hdd = ax_h.twinx()
    ax_hdd.bar(
        [mdates.date2num(c) for c in hdd_centres],
        hdd_values,
        width=hdd_widths,
        color=_COLOUR_HDD,
        alpha=0.18,
        zorder=0,
    )
    ax_hdd.set_ylabel("HDD weight (normalised)", fontsize=9, color=_COLOUR_HDD)
    ax_hdd.tick_params(axis="y", labelcolor=_COLOUR_HDD, labelsize=8)
    ax_hdd.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.3f}"))
    # Push HDD bars behind the kWh lines
    ax_hdd.set_zorder(ax_h.get_zorder() - 1)
    ax_h.set_facecolor("none")  # make left axis background transparent so bars show through
    ax_hdd.set_facecolor("none")

    # ── Heating legend (outside, below subplot) — combine handles from both axes
    hdd_proxy = mpatches.Patch(color=_COLOUR_HDD, alpha=0.4, label="HDD weight (monthly)")
    heat_handles, heat_labels = ax_h.get_legend_handles_labels()
    ax_h.legend(
        handles=[*heat_handles, hdd_proxy],
        labels=[*heat_labels, "HDD weight (monthly)"],
        fontsize=8,
        loc="upper left",
        bbox_to_anchor=(0.0, -0.18),
        ncol=4,
        borderaxespad=0,
        frameon=True,
    )

    # ── Layout and margins ────────────────────────────────────────────────────
    # Must happen before gradient painting so get_position() returns final coords.
    fig.subplots_adjust(left=0.08, right=0.90, top=0.94, bottom=0.08, hspace=0.65)

    # ── Paint seasonal background gradient ──────────────────────────────────
    # Paint on the twinx axes which sit behind the main axes (zorder - 1).
    # Both main + twinx have facecolor="none" so the gradient shows through.
    _paint_seasonal_gradient(ax_cw)
    _paint_seasonal_gradient(ax_hdd)

    # ── Methodology text below each subplot (plain text, no box) ────────────
    # Position relative to each subplot's axes using blended transform:
    # x in axes coords (0 = left edge), y in axes coords (negative = below).
    ax_e.text(
        0.0,
        -0.38,
        _ELEC_METHODOLOGY,
        fontsize=9,
        color="#555555",
        verticalalignment="top",
        transform=ax_e.transAxes,
        wrap=True,
    )
    ax_h.text(
        0.0,
        -0.38,
        _HEAT_METHODOLOGY,
        fontsize=9,
        color="#555555",
        verticalalignment="top",
        transform=ax_h.transAxes,
        wrap=True,
    )

    out = Path(output_path)
    fig.savefig(out, dpi=150, bbox_inches="tight")

    pdf_out = out.with_suffix(".pdf")
    fig.savefig(pdf_out, bbox_inches="tight")

    plt.close(fig)
    return out.resolve()
