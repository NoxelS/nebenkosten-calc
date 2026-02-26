"""PDF report generation using pdf_reports (Pug + WeasyPrint).

Reads the saved forecast chart PNG, base64-encodes it, builds a template
context from :class:`ReportData`, and renders a multi-page PDF report.

WeasyPrint requires system libraries (GLib, Pango, etc.) which on macOS
are typically installed via Homebrew.  The dynamic linker does not search
``/opt/homebrew/lib`` by default, so we patch ``DYLD_FALLBACK_LIBRARY_PATH``
at import time — before WeasyPrint's ``ctypes`` calls run.
"""

from __future__ import annotations

import base64
import calendar
import datetime
import os
import subprocess
import sys
from pathlib import Path

from nebenkosten_calc.report_data import ReportData

# ---------------------------------------------------------------------------
# Homebrew library path fix (macOS)
# ---------------------------------------------------------------------------


def _ensure_homebrew_lib_path() -> None:
    """Ensure Homebrew's lib directory is on DYLD_FALLBACK_LIBRARY_PATH.

    WeasyPrint uses ``ctypes.util.find_library`` / ``ctypes.cdll.LoadLibrary``
    to locate GLib, Pango, etc.  On Apple-Silicon Macs the default search
    path does not include ``/opt/homebrew/lib``, so the import fails with
    "cannot load library 'libgobject-2.0-0'".

    This function detects Homebrew's prefix (works on both Intel and ARM)
    and prepends its ``lib/`` directory to the environment variable so that
    subsequent ``ctypes`` calls succeed.
    """
    if sys.platform != "darwin":
        return

    try:
        prefix = subprocess.check_output(
            ["brew", "--prefix"],  # noqa: S607
            text=True,
            timeout=5,
        ).strip()
    except (FileNotFoundError, subprocess.SubprocessError):
        # Homebrew not installed — nothing we can do
        return

    brew_lib = os.path.join(prefix, "lib")
    if not os.path.isdir(brew_lib):
        return

    env_var = "DYLD_FALLBACK_LIBRARY_PATH"
    current = os.environ.get(env_var, "")
    if brew_lib not in current.split(os.pathsep):
        os.environ[env_var] = f"{brew_lib}{os.pathsep}{current}" if current else brew_lib


# Patch the environment *before* pdf_reports / WeasyPrint is imported.
_ensure_homebrew_lib_path()

_TEMPLATE_PATH = Path(__file__).parent / "report_template.pug"


# ---------------------------------------------------------------------------
# Formatter helpers (passed into the Pug template as callable context vars)
# ---------------------------------------------------------------------------


def _fmt_eur(v: float) -> str:
    """Format a monetary value as '\u20ac 1,234.56'."""
    return f"\u20ac\u00a0{v:,.2f}"


def _fmt_kwh(v: float) -> str:
    """Format energy as '1,234 kWh'."""
    return f"{v:,.0f}\u00a0kWh"


def _fmt_diff_eur(v: float) -> str:
    """Format a signed monetary difference."""
    sign = "+" if v > 0 else ""
    return f"{sign}\u20ac\u00a0{v:,.2f}"


def _fmt_diff_kwh(v: float) -> str:
    """Format a signed energy difference."""
    sign = "+" if v > 0 else ""
    return f"{sign}{v:,.0f}\u00a0kWh"


def _fmt_pct(v: float) -> str:
    """Format a percentage with sign, e.g. '(+12.3 %)'."""
    sign = "+" if v > 0 else ""
    return f"({sign}{v:.1f}\u00a0%)"


def _fmt_price(v: float) -> str:
    """Format a unit price, e.g. '0.1829 \u20ac'."""
    return f"{v:.4f}\u00a0\u20ac"


def _fmt_bf(v: float) -> str:
    """Format a boiler fraction, e.g. '0.75 (75%)'."""
    return f"{v:.2f} ({v * 100:.0f}%)"


# ---------------------------------------------------------------------------
# Chart embedding
# ---------------------------------------------------------------------------

_MONTH_NAMES = [calendar.month_name[i] for i in range(1, 13)]


def _load_chart_data_uri(chart_path: Path) -> str:
    """Read a PNG file and return a base64 data URI string."""
    raw = chart_path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{b64}"


# ---------------------------------------------------------------------------
# Reading rows for the template
# ---------------------------------------------------------------------------


def _reading_rows_to_dicts(rows: list) -> list[dict]:
    """Convert ReadingRow dataclasses to plain dicts for template consumption."""
    result: list[dict] = []
    for row in rows:
        result.append({
            "date": str(row.date),
            "meter_value": f"{row.meter_value:,.1f}",
            "delta_kwh": f"{row.delta_kwh:,.1f}" if row.delta_kwh is not None else "\u2014",
            "days": str(row.days_since_prev) if row.days_since_prev is not None else "\u2014",
            "daily_rate": f"{row.daily_rate:,.2f}" if row.daily_rate is not None else "\u2014",
        })
    return result


# ---------------------------------------------------------------------------
# Monthly parameters table
# ---------------------------------------------------------------------------


def _build_monthly_params(data: ReportData) -> list[dict]:
    """Build a list of dicts with monthly HDD, cold-water, and electricity weights."""
    params: list[dict] = []
    for month_num in range(1, 13):
        params.append({
            "month_name": _MONTH_NAMES[month_num - 1],
            "hdd_weight": f"{data.config.hdd_weights[month_num]:.4f}",
            "cold_water_temp": f"{data.config.cold_water_temps[month_num]:.1f}\u00a0\u00b0C",
            "elec_weight": f"{data.config.electricity_weights[month_num]:.4f}",
        })
    return params


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_report(data: ReportData, output: Path) -> Path:
    """Generate a PDF report from pre-computed :class:`ReportData`.

    Args:
        data: The shared report data structure (from ``build_report_data``).
        output: Destination path for the PDF file.

    Returns:
        The *output* path (for convenience).
    """
    # Billing end display (end is exclusive, so show day before)
    billing_end_display = str(data.billing_end - datetime.timedelta(days=1))

    chart_data = _load_chart_data_uri(data.chart_path)

    progress_pct_clamped = min(100.0, max(0.0, data.progress_pct))

    context = {
        # Metadata
        "billing_start": str(data.billing_start),
        "billing_end_display": billing_end_display,
        "today": str(data.today),
        "generated_at": data.generated_at.strftime("%Y-%m-%d %H:%M"),
        "tenants": data.tenants,
        "elapsed_days": data.elapsed_days,
        "total_days": data.total_days,
        "progress_pct": f"{data.progress_pct:.1f}",
        "progress_pct_clamped": f"{progress_pct_clamped:.1f}",
        # Utility reports
        "elec": data.electricity,
        "heat": data.heating,
        # Combined
        "combined": data.combined,
        # Config (for configuration summary)
        "config": data.config,
        # Chart
        "chart_data": chart_data,
        # Reading tables
        "elec_readings": _reading_rows_to_dicts(data.elec_reading_rows),
        "heat_readings": _reading_rows_to_dicts(data.heat_reading_rows),
        # Monthly parameters
        "monthly_params": _build_monthly_params(data),
        # Variance floors
        "variance_floor_pct_elec": f"{data.config.electricity.variance_floor_pct:.0f}",
        "variance_floor_pct_heat": f"{data.config.heating.variance_floor_pct:.0f}",
        # Formatter functions (callable from Pug via #{func(arg)})
        "fmt_eur": _fmt_eur,
        "fmt_kwh": _fmt_kwh,
        "fmt_diff_eur": _fmt_diff_eur,
        "fmt_diff_kwh": _fmt_diff_kwh,
        "fmt_pct": _fmt_pct,
        "fmt_price": _fmt_price,
        "fmt_bf": _fmt_bf,
    }

    pug_to_html, write_report = _import_pdf_reports()

    html = pug_to_html(str(_TEMPLATE_PATH), **context)
    write_report(html, str(output), use_default_styling=False)

    return output


def _import_pdf_reports():
    """Lazily import pdf_reports (and thereby WeasyPrint).

    This must be called *after* ``_ensure_homebrew_lib_path()`` has run so
    that ctypes can find the required system libraries on macOS.
    """
    from pdf_reports import pug_to_html, write_report

    return pug_to_html, write_report
