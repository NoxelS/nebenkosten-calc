"""Tests for report_data module — shared dataclasses and build_report_data()."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from nebenkosten_calc.config import Config, ElectricityConfig, HeatingConfig
from nebenkosten_calc.forecast import CostResult, ForecastResult
from nebenkosten_calc.readings import Reading
from nebenkosten_calc.report_data import (
    ReportData,
    build_report_data,
)

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


def _make_hdd_weights() -> dict[int, float]:
    """Normalised HDD weights (sum to 1.0)."""
    raw = [0.18, 0.15, 0.12, 0.07, 0.03, 0.01, 0.005, 0.005, 0.03, 0.08, 0.13, 0.17]
    total = sum(raw)
    return {i + 1: v / total for i, v in enumerate(raw)}


def _make_cold_water_temps() -> dict[int, float]:
    return {
        1: 8.0,
        2: 7.5,
        3: 8.5,
        4: 10.0,
        5: 12.0,
        6: 15.0,
        7: 17.0,
        8: 17.0,
        9: 15.0,
        10: 12.0,
        11: 10.0,
        12: 8.5,
    }


def _make_electricity_weights(cold_water_temps: dict[int, float]) -> dict[int, float]:
    hot_water_target = 50.0
    raw = {m: hot_water_target - t for m, t in cold_water_temps.items()}
    total = sum(raw.values())
    return {m: w / total for m, w in raw.items()}


def _make_config() -> Config:
    cwt = _make_cold_water_temps()
    return Config(
        billing_start=datetime.date(2025, 10, 6),
        billing_end=datetime.date(2026, 10, 6),
        tenants=3,
        electricity=ElectricityConfig(
            price_per_kwh=0.2596,
            base_price_yearly=161.60,
            variance_floor_pct=20.0,
            contracted_kwh=3500.0,
            boiler_fraction_min=0.60,
            boiler_fraction_avg=0.75,
            boiler_fraction_max=0.85,
        ),
        heating=HeatingConfig(
            price_per_kwh=0.1829,
            base_price_yearly=234.58,
            variance_floor_pct=20.0,
            contracted_kwh=15360.0,
        ),
        hdd_weights=_make_hdd_weights(),
        cold_water_temps=cwt,
        electricity_weights=_make_electricity_weights(cwt),
    )


def _make_forecast(expected: float = 3000.0, spread: float = 300.0) -> ForecastResult:
    return ForecastResult(
        observed_kwh=expected * 0.4,
        projected_kwh=expected * 0.6,
        expected_kwh=expected,
        min_kwh=expected - spread,
        max_kwh=expected + spread,
    )


def _make_cost(forecast: ForecastResult, price: float = 0.2596, base: float = 161.60, tenants: int = 3) -> CostResult:
    from nebenkosten_calc.forecast import compute_costs

    return compute_costs(forecast, price_per_kwh=price, base_price_yearly=base, tenants=tenants)


def _make_readings(
    start_date: datetime.date, count: int = 4, start_value: float = 1000.0, increment: float = 200.0
) -> list[Reading]:
    return [
        Reading(date=start_date + datetime.timedelta(days=30 * i), value=start_value + increment * i)
        for i in range(count)
    ]


def _make_report_data() -> ReportData:
    config = _make_config()
    elec_forecast = _make_forecast(3000.0, 300.0)
    heat_forecast = _make_forecast(12000.0, 1200.0)
    elec_cost = _make_cost(elec_forecast, config.electricity.price_per_kwh, config.electricity.base_price_yearly)
    heat_cost = _make_cost(heat_forecast, config.heating.price_per_kwh, config.heating.base_price_yearly)
    elec_readings = _make_readings(datetime.date(2025, 10, 1), count=4, start_value=5000.0, increment=250.0)
    heat_readings = _make_readings(datetime.date(2025, 10, 1), count=4, start_value=10000.0, increment=800.0)
    return build_report_data(
        config=config,
        elec_forecast=elec_forecast,
        heat_forecast=heat_forecast,
        elec_cost=elec_cost,
        heat_cost=heat_cost,
        elec_readings=elec_readings,
        heat_readings=heat_readings,
        chart_path=Path("forecast.png"),
    )


# ===========================================================================
# Tests for build_report_data
# ===========================================================================


class TestBuildReportData:
    """Tests for the top-level build_report_data factory function."""

    def test_returns_report_data(self) -> None:
        data = _make_report_data()
        assert isinstance(data, ReportData)

    def test_billing_period_matches_config(self) -> None:
        data = _make_report_data()
        assert data.billing_start == datetime.date(2025, 10, 6)
        assert data.billing_end == datetime.date(2026, 10, 6)

    def test_tenants_matches_config(self) -> None:
        data = _make_report_data()
        assert data.tenants == 3

    def test_total_days_is_365(self) -> None:
        data = _make_report_data()
        assert data.total_days == 365

    def test_progress_pct_clamped_to_100(self) -> None:
        data = _make_report_data()
        assert 0.0 <= data.progress_pct <= 100.0

    def test_chart_path_stored(self) -> None:
        data = _make_report_data()
        assert data.chart_path == Path("forecast.png")

    def test_generated_at_is_recent(self) -> None:
        data = _make_report_data()
        now = datetime.datetime.now()
        assert abs((now - data.generated_at).total_seconds()) < 5


# ===========================================================================
# Tests for UtilityReport derived values
# ===========================================================================


class TestUtilityReport:
    """Tests for the per-utility derived values."""

    def test_electricity_report_name(self) -> None:
        data = _make_report_data()
        assert data.electricity.name == "Electricity"

    def test_heating_report_name(self) -> None:
        data = _make_report_data()
        assert data.heating.name == "Heating (Fernwaerme)"

    def test_contracted_energy_cost(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.contracted_energy_cost == pytest.approx(u.contracted_kwh * u.price_per_kwh)

    def test_contracted_total_cost(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.contracted_total_cost == pytest.approx(u.contracted_energy_cost + u.base_price_yearly)

    def test_forecast_energy_excludes_grundpreis(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.forecast_energy_exp == pytest.approx(u.cost.expected_eur - u.base_price_yearly)
        assert u.forecast_energy_min == pytest.approx(u.cost.min_eur - u.base_price_yearly)
        assert u.forecast_energy_max == pytest.approx(u.cost.max_eur - u.base_price_yearly)

    def test_diff_kwh_is_forecast_minus_contracted(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.diff_kwh_exp == pytest.approx(u.forecast.expected_kwh - u.contracted_kwh)
        assert u.diff_kwh_min == pytest.approx(u.forecast.min_kwh - u.contracted_kwh)
        assert u.diff_kwh_max == pytest.approx(u.forecast.max_kwh - u.contracted_kwh)

    def test_diff_eur_is_forecast_minus_contracted_cost(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.diff_eur_exp == pytest.approx(u.cost.expected_eur - u.contracted_total_cost)

    def test_diff_pct_computed_correctly(self) -> None:
        data = _make_report_data()
        u = data.electricity
        expected_pct = u.diff_eur_exp / u.contracted_total_cost * 100
        assert u.diff_pct_exp == pytest.approx(expected_pct)

    def test_projected_remainder(self) -> None:
        data = _make_report_data()
        u = data.electricity
        assert u.projected_min_kwh == pytest.approx(u.forecast.min_kwh - u.forecast.observed_kwh)
        assert u.projected_max_kwh == pytest.approx(u.forecast.max_kwh - u.forecast.observed_kwh)


# ===========================================================================
# Tests for CombinedReport
# ===========================================================================


class TestCombinedReport:
    """Tests for the combined/WG/per-tenant derived values."""

    def test_total_contracted_is_sum(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.total_contracted == pytest.approx(
            data.electricity.contracted_total_cost + data.heating.contracted_total_cost
        )

    def test_total_forecast_is_sum(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.total_forecast_exp == pytest.approx(
            data.electricity.cost.expected_eur + data.heating.cost.expected_eur
        )

    def test_diff_is_forecast_minus_contracted(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.diff_exp == pytest.approx(c.total_forecast_exp - c.total_contracted)

    def test_per_month_values(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.total_contracted_pm == pytest.approx(c.total_contracted / 12)
        assert c.total_exp_pm == pytest.approx(c.total_forecast_exp / 12)

    def test_per_tenant_values(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.contracted_pt == pytest.approx(c.total_contracted / 3)
        assert c.exp_pt == pytest.approx(c.total_forecast_exp / 3)

    def test_per_tenant_per_month_values(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.contracted_ptpm == pytest.approx(c.total_contracted / 3 / 12)
        assert c.exp_ptpm == pytest.approx(c.total_forecast_exp / 3 / 12)

    def test_diff_pct(self) -> None:
        data = _make_report_data()
        c = data.combined
        expected_pct = c.diff_exp / c.total_contracted * 100
        assert c.diff_pct_exp == pytest.approx(expected_pct)

    def test_min_lte_expected_lte_max(self) -> None:
        data = _make_report_data()
        c = data.combined
        assert c.total_forecast_min <= c.total_forecast_exp <= c.total_forecast_max


# ===========================================================================
# Tests for ReadingRow
# ===========================================================================


class TestReadingRows:
    """Tests for the reading detail rows."""

    def test_first_row_has_no_delta(self) -> None:
        data = _make_report_data()
        first = data.elec_reading_rows[0]
        assert first.delta_kwh is None
        assert first.days_since_prev is None
        assert first.daily_rate is None

    def test_subsequent_rows_have_delta(self) -> None:
        data = _make_report_data()
        for row in data.elec_reading_rows[1:]:
            assert row.delta_kwh is not None
            assert row.days_since_prev is not None
            assert row.daily_rate is not None

    def test_delta_computed_correctly(self) -> None:
        data = _make_report_data()
        rows = data.elec_reading_rows
        assert rows[1].delta_kwh == pytest.approx(250.0)  # increment is 250

    def test_daily_rate_positive(self) -> None:
        data = _make_report_data()
        for row in data.elec_reading_rows[1:]:
            assert row.daily_rate > 0  # type: ignore[operator]

    def test_number_of_rows_matches_readings(self) -> None:
        data = _make_report_data()
        assert len(data.elec_reading_rows) == 4
        assert len(data.heat_reading_rows) == 4


# ===========================================================================
# Tests for obs_date_range helper
# ===========================================================================


class TestObsDateRange:
    """Tests for the _obs_date_range output stored in UtilityReport."""

    def test_obs_date_range_format(self) -> None:
        data = _make_report_data()
        # Should contain ' -> ' separator
        assert " -> " in data.electricity.obs_date_range
        assert " -> " in data.heating.obs_date_range

    def test_obs_date_range_has_valid_dates(self) -> None:
        data = _make_report_data()
        parts = data.electricity.obs_date_range.split(" -> ")
        assert len(parts) == 2
        # Both should parse as ISO dates without error
        datetime.date.fromisoformat(parts[0])
        datetime.date.fromisoformat(parts[1])
