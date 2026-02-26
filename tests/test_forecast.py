"""Tests for forecast cost computation."""

from __future__ import annotations

import pytest

from nebenkosten_calc.forecast import ForecastResult, compute_costs


def _make_forecast(expected: float, spread: float = 0.0) -> ForecastResult:
    return ForecastResult(
        observed_kwh=expected / 2,
        projected_kwh=expected / 2,
        expected_kwh=expected,
        min_kwh=expected - spread,
        max_kwh=expected + spread,
    )


class TestComputeCosts:
    def test_expected_cost_energy_plus_base(self) -> None:
        forecast = _make_forecast(1000.0)
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=120.0, tenants=1)
        assert result.expected_eur == pytest.approx(1000.0 * 0.30 + 120.0)

    def test_min_cost_uses_min_consumption(self) -> None:
        forecast = _make_forecast(1000.0, spread=100.0)
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=0.0, tenants=1)
        assert result.min_eur == pytest.approx(900.0 * 0.30)

    def test_max_cost_uses_max_consumption(self) -> None:
        forecast = _make_forecast(1000.0, spread=100.0)
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=0.0, tenants=1)
        assert result.max_eur == pytest.approx(1100.0 * 0.30)

    def test_per_tenant_split(self) -> None:
        forecast = _make_forecast(1000.0)
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=0.0, tenants=3)
        assert result.expected_per_tenant == pytest.approx(result.expected_eur / 3)
        assert result.min_per_tenant == pytest.approx(result.min_eur / 3)
        assert result.max_per_tenant == pytest.approx(result.max_eur / 3)

    def test_base_price_shared_among_tenants(self) -> None:
        forecast = _make_forecast(0.0)  # zero consumption → only base price
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=300.0, tenants=3)
        assert result.expected_per_tenant == pytest.approx(100.0)

    def test_min_lte_expected_lte_max(self) -> None:
        forecast = _make_forecast(1000.0, spread=200.0)
        result = compute_costs(forecast, price_per_kwh=0.30, base_price_yearly=50.0, tenants=2)
        assert result.min_eur <= result.expected_eur <= result.max_eur

    def test_real_electricity_prices(self) -> None:
        """Smoke test with actual configured prices."""
        forecast = _make_forecast(3000.0, spread=300.0)
        result = compute_costs(
            forecast,
            price_per_kwh=0.2596,
            base_price_yearly=161.60,
            tenants=3,
        )
        assert result.expected_eur == pytest.approx(3000.0 * 0.2596 + 161.60)
        assert result.expected_per_tenant == pytest.approx(result.expected_eur / 3)

    def test_real_heating_prices(self) -> None:
        """Smoke test with actual Fernwärme prices."""
        forecast = _make_forecast(10000.0, spread=1000.0)
        result = compute_costs(
            forecast,
            price_per_kwh=0.1829,
            base_price_yearly=234.58,
            tenants=3,
        )
        assert result.expected_eur == pytest.approx(10000.0 * 0.1829 + 234.58)
