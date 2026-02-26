"""Shared forecast and cost result dataclasses used across modules."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ForecastResult:
    """Full-year consumption forecast with uncertainty bounds.

    All values in kWh.
    """

    observed_kwh: float  # Consumption confirmed from actual readings so far
    projected_kwh: float  # Expected additional consumption for remaining period
    expected_kwh: float  # Total expected full-year consumption (observed + projected)
    min_kwh: float  # Lower bound (optimistic scenario)
    max_kwh: float  # Upper bound (pessimistic scenario)


@dataclass(frozen=True)
class CostResult:
    """Cost forecast for one utility (electricity or heating)."""

    expected_eur: float  # Expected total cost including base price
    min_eur: float  # Lower bound total cost
    max_eur: float  # Upper bound total cost

    expected_per_tenant: float
    min_per_tenant: float
    max_per_tenant: float


def compute_costs(
    forecast: ForecastResult,
    price_per_kwh: float,
    base_price_yearly: float,
    tenants: int,
) -> CostResult:
    """Convert a consumption forecast into a cost result.

    Args:
        forecast: Consumption forecast in kWh.
        price_per_kwh: Unit energy price in €/kWh.
        base_price_yearly: Annual base price (Grundpreis) in €/year.
        tenants: Number of tenants sharing the cost equally.

    Returns:
        CostResult with total and per-tenant costs.
    """

    def _total(kwh: float) -> float:
        return kwh * price_per_kwh + base_price_yearly

    expected = _total(forecast.expected_kwh)
    minimum = _total(forecast.min_kwh)
    maximum = _total(forecast.max_kwh)

    return CostResult(
        expected_eur=expected,
        min_eur=minimum,
        max_eur=maximum,
        expected_per_tenant=expected / tenants,
        min_per_tenant=minimum / tenants,
        max_per_tenant=maximum / tenants,
    )
