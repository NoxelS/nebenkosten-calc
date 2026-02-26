"""Tests for heating extrapolation model."""

from __future__ import annotations

import datetime

import pytest

from nebenkosten_calc.heating import extrapolate
from nebenkosten_calc.readings import Reading

_START = datetime.date(2025, 1, 1)
_END = datetime.date(2026, 1, 1)

# Standard HDD weights (normalised copy)
_RAW_WEIGHTS = {
    1: 0.170,
    2: 0.150,
    3: 0.120,
    4: 0.070,
    5: 0.030,
    6: 0.005,
    7: 0.003,
    8: 0.003,
    9: 0.029,
    10: 0.080,
    11: 0.130,
    12: 0.160,
}
_TOTAL = sum(_RAW_WEIGHTS.values())
_HDD = {k: v / _TOTAL for k, v in _RAW_WEIGHTS.items()}


def _r(date_str: str, value: float) -> Reading:
    return Reading(date=datetime.date.fromisoformat(date_str), value=value)


class TestExtrapolateHeating:
    def test_single_reading_returns_zero_observed(self) -> None:
        readings = [_r("2025-01-01", 0.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.observed_kwh == pytest.approx(0.0)

    def test_min_lte_expected_lte_max(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 5000.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.min_kwh <= result.expected_kwh
        assert result.expected_kwh <= result.max_kwh

    def test_min_never_negative(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-02-01", 500.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.min_kwh >= 0.0

    def test_full_year_covered_no_projection(self) -> None:
        """Last reading at billing_end → no projection needed."""
        readings = [_r("2025-01-01", 0.0), _r("2026-01-01", 8000.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.projected_kwh == pytest.approx(0.0, abs=1.0)

    def test_observed_plus_projected_equals_expected(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 5000.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.observed_kwh + result.projected_kwh == pytest.approx(result.expected_kwh, rel=1e-9)

    def test_summer_months_lower_share(self) -> None:
        """HDD weights: the Jul-Dec period has more remaining HDD weight than Nov-Dec."""
        # From July 1st: summer + autumn + winter remaining (6 months, mixed HDD)
        readings_from_july = [_r("2025-01-01", 0.0), _r("2025-07-01", 5000.0)]
        # From November 1st: only Nov + Dec remaining (2 months, high HDD)
        readings_from_nov = [_r("2025-01-01", 0.0), _r("2025-11-01", 5000.0)]

        result_from_july = extrapolate(readings_from_july, _START, _END, _HDD, 0.0)
        result_from_nov = extrapolate(readings_from_nov, _START, _END, _HDD, 0.0)

        # July start has MORE remaining months, so more projected consumption despite similar rate
        assert result_from_july.projected_kwh > result_from_nov.projected_kwh

    def test_variance_floor_applied(self) -> None:
        """Constant rate → std = 0 → floor must give non-zero spread."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 5000.0)]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.max_kwh > result.min_kwh

    def test_empty_readings_raises(self) -> None:
        with pytest.raises(ValueError):
            extrapolate([], _START, _END, _HDD, 10.0)

    def test_multiple_readings(self) -> None:
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 3000.0),
            _r("2025-07-01", 3200.0),
        ]
        result = extrapolate(readings, _START, _END, _HDD, 10.0)
        assert result.observed_kwh > 0.0
        assert result.expected_kwh > result.observed_kwh

    def test_hdd_weights_affect_projected_kwh(self) -> None:
        """Increasing remaining-month HDD weights boosts projected consumption.

        If we give the remaining months (Aug-Dec) more HDD weight relative to
        the observed months, the projection should increase.
        """
        # Weights strongly favouring the remaining Aug-Dec period
        summer_heavy = {k: (0.15 if k in (8, 9, 10, 11, 12) else 0.01) for k in range(1, 13)}
        total_s = sum(summer_heavy.values())
        summer_heavy_norm = {k: v / total_s for k, v in summer_heavy.items()}

        # Weights strongly favouring the already-observed Jan-Jul period
        observed_heavy = {k: (0.15 if k in (1, 2, 3, 4, 5, 6, 7) else 0.01) for k in range(1, 13)}
        total_o = sum(observed_heavy.values())
        observed_heavy_norm = {k: v / total_o for k, v in observed_heavy.items()}

        readings = [_r("2025-01-01", 0.0), _r("2025-08-01", 3000.0)]
        r_remaining_heavy = extrapolate(readings, _START, _END, summer_heavy_norm, 0.0)
        r_observed_heavy = extrapolate(readings, _START, _END, observed_heavy_norm, 0.0)

        # More weight on remaining months -> higher projected consumption
        assert r_remaining_heavy.projected_kwh > r_observed_heavy.projected_kwh
