"""Tests for electricity extrapolation model."""

from __future__ import annotations

import calendar
import datetime

import pytest

from nebenkosten_calc.electricity import extrapolate
from nebenkosten_calc.readings import Reading

_START = datetime.date(2025, 1, 1)
_END = datetime.date(2026, 1, 1)
_FLOOR = 5.0  # percent

# Flat uniform weights (no seasonality) — used for tests that don't care about seasonal shape
_FLAT_WEIGHTS: dict[int, float] = dict.fromkeys(range(1, 13), 1.0 / 12)

# Weights that peak in winter (Jan/Feb) and trough in summer (Jul/Aug).
# Derived from a standard German cold-water temperature profile:
#   weight[m] proportional to (50 - cold_water_temp[m]), normalised.
_COLD_WATER_TEMPS = {
    1: 7.0,
    2: 7.0,
    3: 9.0,
    4: 11.0,
    5: 13.0,
    6: 15.0,
    7: 17.0,
    8: 17.0,
    9: 14.0,
    10: 12.0,
    11: 9.0,
    12: 7.5,
}
_HOT = 50.0
_raw = {m: _HOT - t for m, t in _COLD_WATER_TEMPS.items()}
_total = sum(_raw.values())
_SEASONAL_WEIGHTS: dict[int, float] = {m: w / _total for m, w in _raw.items()}

# Default boiler fractions used where the three-fraction model is not the focus
_BF_MIN = 0.60
_BF_AVG = 0.75
_BF_MAX = 0.85


def _r(date_str: str, value: float) -> Reading:
    return Reading(date=datetime.date.fromisoformat(date_str), value=value)


def _x(
    readings: list[Reading],
    start: datetime.date = _START,
    end: datetime.date = _END,
    floor: float = _FLOOR,
    bf_min: float = _BF_MIN,
    bf_avg: float = _BF_AVG,
    bf_max: float = _BF_MAX,
    weights: dict[int, float] | None = None,
):
    """Convenience wrapper for extrapolate() with sensible defaults."""
    return extrapolate(
        readings,
        start,
        end,
        floor,
        bf_min,
        bf_avg,
        bf_max,
        weights if weights is not None else _SEASONAL_WEIGHTS,
    )


class TestExtrapolateKnownValues:
    def test_full_year_covered_no_projection(self) -> None:
        """If readings cover the full billing year, remaining projection is near zero."""
        # billing_end = 2026-01-01 (exclusive), so a reading on that date has 0 remaining days
        readings = [_r("2025-01-01", 0.0), _r("2026-01-01", 3650.0)]
        result = _x(readings, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        assert result.projected_kwh == pytest.approx(0.0, abs=1e-9)

    def test_single_reading_returns_zero_observed(self) -> None:
        readings = [_r("2025-01-01", 1000.0)]
        result = _x(readings)
        assert result.observed_kwh == pytest.approx(0.0)

    def test_two_readings_constant_rate_projection(self) -> None:
        """With flat weights and equal bf_min=avg=max=0, projection matches simple linear."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        result = _x(readings, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        delta_days = (datetime.date(2025, 7, 1) - datetime.date(2025, 1, 1)).days
        rate = 1800.0 / delta_days
        remaining = (_END - datetime.date(2025, 7, 1)).days
        expected_projection = rate * remaining
        assert result.projected_kwh == pytest.approx(expected_projection, rel=1e-6)

    def test_min_always_lte_expected(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-06-15", 1500.0)]
        result = _x(readings)
        assert result.min_kwh <= result.expected_kwh

    def test_max_always_gte_expected(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-06-15", 1500.0)]
        result = _x(readings)
        assert result.max_kwh >= result.expected_kwh

    def test_min_never_negative(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-02-01", 1.0)]
        result = _x(readings)
        assert result.min_kwh >= 0.0

    def test_observed_plus_projected_equals_expected(self) -> None:
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1000.0)]
        result = _x(readings)
        assert result.observed_kwh + result.projected_kwh == pytest.approx(result.expected_kwh, rel=1e-9)

    def test_variance_floor_applied(self) -> None:
        """All readings identical → std would be 0 → floor must kick in → min < expected."""
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),  # exactly 10/day
            _r("2025-07-01", 1810.0),  # exactly 10/day (91 days)
        ]
        floor_pct = 10.0
        result = _x(readings, floor=floor_pct, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        assert result.min_kwh < result.expected_kwh

    def test_multiple_readings_variance_widens_band(self) -> None:
        """Inconsistent daily rates should produce a wider band than consistent ones."""
        consistent = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),
            _r("2025-07-01", 1810.0),
        ]
        inconsistent = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 300.0),  # slow start
            _r("2025-07-01", 2500.0),  # fast end
        ]
        r_consistent = _x(consistent, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        r_inconsistent = _x(inconsistent, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        band_consistent = r_consistent.max_kwh - r_consistent.min_kwh
        band_inconsistent = r_inconsistent.max_kwh - r_inconsistent.min_kwh
        assert band_inconsistent > band_consistent

    def test_empty_readings_raises(self) -> None:
        with pytest.raises(ValueError):
            _x([])

    def test_spread_grows_with_remaining_days(self) -> None:
        """The rate spread = std * remaining_days. Compare short vs long remainder."""
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        short_end = datetime.date(2025, 4, 11)
        long_end = datetime.date(2025, 10, 1)
        # Use equal bf_min=avg=max to isolate the rate-spread effect
        r_short = _x(readings, end=short_end, floor=_FLOOR, bf_min=0.5, bf_avg=0.5, bf_max=0.5)
        r_long = _x(readings, end=long_end, floor=_FLOOR, bf_min=0.5, bf_avg=0.5, bf_max=0.5)
        band_short = r_short.max_kwh - r_short.min_kwh
        band_long = r_long.max_kwh - r_long.min_kwh
        assert band_long > band_short

    def test_spread_ratio_matches_remaining_days(self) -> None:
        """Spread should scale linearly with remaining_days (not sqrt).

        Use equal bf_min=avg=max so the band comes purely from the rate spread.
        """
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),
            _r("2025-07-01", 1700.0),  # different rate → non-zero std
        ]
        end_a = datetime.date(2025, 9, 1)
        end_b = datetime.date(2025, 11, 1)
        r_a = _x(readings, end=end_a, floor=0.0, bf_min=0.5, bf_avg=0.5, bf_max=0.5)
        r_b = _x(readings, end=end_b, floor=0.0, bf_min=0.5, bf_avg=0.5, bf_max=0.5)

        days_a = (end_a - datetime.date(2025, 7, 1)).days
        days_b = (end_b - datetime.date(2025, 7, 1)).days

        band_a = r_a.max_kwh - r_a.min_kwh
        band_b = r_b.max_kwh - r_b.min_kwh

        # band ∝ remaining_days  (linear scaling)
        ratio_bands = band_b / band_a
        ratio_days = days_b / days_a
        assert ratio_bands == pytest.approx(ratio_days, rel=1e-6)


class TestSeasonalModel:
    def test_boiler_fraction_zero_gives_linear(self) -> None:
        """With all three fractions = 0.0 the entire projection is flat."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        delta_days = (datetime.date(2025, 7, 1) - datetime.date(2025, 1, 1)).days
        rate = 1800.0 / delta_days
        remaining = (_END - datetime.date(2025, 7, 1)).days

        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_SEASONAL_WEIGHTS)
        expected_linear = rate * remaining
        assert result.projected_kwh == pytest.approx(expected_linear, rel=1e-6)

    def test_seasonal_projection_lower_in_summer(self) -> None:
        """Projected consumption is lower when the remaining window is summer-heavy.

        Both windows have ~91 remaining days at the same mean rate (10 kWh/day),
        but one falls in summer (Apr-Jul) and one in autumn/winter (Oct-Jan).
        With boiler_fraction=1.0 (fully seasonal), the winter window projects more.
        """
        # Summer case: last reading Apr 1, billing ends Jul 1 (91 remaining days)
        readings_summer = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),  # 90 days * 10 kWh/day
        ]
        r_summer = _x(
            readings_summer,
            start=datetime.date(2025, 1, 1),
            end=datetime.date(2025, 7, 1),
            floor=0.0,
            bf_min=1.0,
            bf_avg=1.0,
            bf_max=1.0,
        )

        # Winter case: last reading Oct 1, billing ends Jan 1 (92 remaining days)
        readings_winter = [
            _r("2025-07-01", 0.0),
            _r("2025-10-01", 920.0),  # 92 days * 10 kWh/day
        ]
        r_winter = _x(
            readings_winter,
            start=datetime.date(2025, 7, 1),
            end=datetime.date(2026, 1, 1),
            floor=0.0,
            bf_min=1.0,
            bf_avg=1.0,
            bf_max=1.0,
        )
        assert r_winter.projected_kwh > r_summer.projected_kwh

    def test_boiler_fraction_one_gives_fully_seasonal(self) -> None:
        """With all three fractions = 1.0, projection equals the purely seasonal result.

        The seasonal model annualises the daily rate (daily_rate * 365) and then
        distributes it across months by electricity_weights.  For the remaining
        window [proj_start, billing_end) only the covered portion of each month
        contributes.
        """
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        delta_days = (datetime.date(2025, 7, 1) - datetime.date(2025, 1, 1)).days
        mean_rate = 1800.0 / delta_days
        proj_start = datetime.date(2025, 7, 1)

        # Manually compute the expected seasonal projection (annualise-then-slice)
        annual_total = mean_rate * 365
        expected_seasonal = 0.0
        cur = proj_start.replace(day=1)
        while cur < _END.replace(day=1):
            dim = calendar.monthrange(cur.year, cur.month)[1]
            month_end = (
                datetime.date(cur.year + 1, 1, 1) if cur.month == 12 else datetime.date(cur.year, cur.month + 1, 1)
            )
            eff_start = max(cur, proj_start)
            eff_end = min(month_end, _END)
            if eff_end > eff_start:
                covered = (eff_end - eff_start).days
                expected_seasonal += annual_total * _SEASONAL_WEIGHTS[cur.month] * covered / dim
            cur = datetime.date(cur.year + 1, 1, 1) if cur.month == 12 else cur.replace(month=cur.month + 1)

        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.projected_kwh == pytest.approx(expected_seasonal, rel=1e-6)


class TestThreeFractionModel:
    def test_wider_band_with_different_fractions(self) -> None:
        """Using distinct min/avg/max fractions produces a wider band than equal ones."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        # Equal fractions: band comes only from rate spread
        r_equal = _x(readings, floor=0.0, bf_min=0.75, bf_avg=0.75, bf_max=0.75)
        # Spread fractions: band also includes boiler fraction uncertainty
        r_spread = _x(readings, floor=0.0, bf_min=0.60, bf_avg=0.75, bf_max=0.85)
        band_equal = r_equal.max_kwh - r_equal.min_kwh
        band_spread = r_spread.max_kwh - r_spread.min_kwh
        assert band_spread > band_equal

    def test_expected_uses_avg_fraction(self) -> None:
        """The expected (centre) result must equal the projection with bf_avg."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        result = _x(readings, floor=0.0)
        result_avg_only = _x(readings, floor=0.0, bf_min=_BF_AVG, bf_avg=_BF_AVG, bf_max=_BF_AVG)
        assert result.expected_kwh == pytest.approx(result_avg_only.expected_kwh, rel=1e-9)

    def test_min_uses_min_fraction(self) -> None:
        """The min result (centre part) must equal the projection with bf_min minus spread."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        # With zero floor and equal fractions, band = 0 → min = expected
        r_min_only = _x(readings, floor=0.0, bf_min=_BF_MIN, bf_avg=_BF_MIN, bf_max=_BF_MIN)
        # Full model with spread fractions but zero floor: min centre = r_min_only.expected
        r_full = _x(readings, floor=0.0)
        # min_kwh ≤ r_min_only.expected_kwh  (spread can only subtract from centre)
        assert r_full.min_kwh <= r_min_only.expected_kwh + 1e-9

    def test_max_uses_max_fraction(self) -> None:
        """The max result must be >= the projection with bf_max."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        r_max_only = _x(readings, floor=0.0, bf_min=_BF_MAX, bf_avg=_BF_MAX, bf_max=_BF_MAX)
        r_full = _x(readings, floor=0.0)
        assert r_full.max_kwh >= r_max_only.expected_kwh - 1e-9

    def test_equal_fractions_band_equals_rate_spread_only(self) -> None:
        """When all three fractions are equal the band reduces to 2 * rate_spread."""
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),
            _r("2025-07-01", 1700.0),  # non-zero std
        ]
        frac = 0.70
        result = _x(readings, floor=0.0, bf_min=frac, bf_avg=frac, bf_max=frac)
        # With equal fractions, min/max are symmetric around expected
        assert result.max_kwh - result.expected_kwh == pytest.approx(result.expected_kwh - result.min_kwh, rel=1e-6)


# ---------------------------------------------------------------------------
# Extensive tests: boiler_fraction = 0 (fully linear, no seasonal effect)
# ---------------------------------------------------------------------------


class TestBoilerFractionZero:
    """When boiler_fraction = 0.0 the entire load is base (flat).

    The seasonal weights should have zero influence -- the model must behave
    identically to a pure linear extrapolation regardless of which months the
    remaining window covers.
    """

    def test_projection_equals_rate_times_remaining_days(self) -> None:
        """Core identity: projected_kwh = mean_rate * remaining_days."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        remaining = (_END - datetime.date(2025, 7, 1)).days
        rate = 1800.0 / 181
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        assert result.projected_kwh == pytest.approx(rate * remaining, rel=1e-6)

    def test_seasonal_weights_ignored(self) -> None:
        """Result is identical whether using flat or seasonal weights."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        r_flat = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_FLAT_WEIGHTS)
        r_seasonal = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0, weights=_SEASONAL_WEIGHTS)
        assert r_flat.projected_kwh == pytest.approx(r_seasonal.projected_kwh, rel=1e-9)
        assert r_flat.expected_kwh == pytest.approx(r_seasonal.expected_kwh, rel=1e-9)

    def test_summer_and_winter_windows_proportional_to_days(self) -> None:
        """Summer and winter windows project proportionally to their day counts."""
        # Summer window: Apr-Oct (183 days)
        readings_s = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        r_summer = _x(
            readings_s,
            end=datetime.date(2025, 10, 1),
            floor=0.0,
            bf_min=0.0,
            bf_avg=0.0,
            bf_max=0.0,
        )
        # Winter window: Oct-Apr (182 days)
        readings_w = [_r("2025-07-01", 0.0), _r("2025-10-01", 920.0)]
        r_winter = _x(
            readings_w,
            start=datetime.date(2025, 7, 1),
            end=datetime.date(2026, 4, 1),
            floor=0.0,
            bf_min=0.0,
            bf_avg=0.0,
            bf_max=0.0,
        )
        rate_s = 900.0 / 90
        rate_w = 920.0 / 92
        remaining_s = (datetime.date(2025, 10, 1) - datetime.date(2025, 4, 1)).days
        remaining_w = (datetime.date(2026, 4, 1) - datetime.date(2025, 10, 1)).days
        assert r_summer.projected_kwh == pytest.approx(rate_s * remaining_s, rel=1e-6)
        assert r_winter.projected_kwh == pytest.approx(rate_w * remaining_w, rel=1e-6)

    def test_full_year_projection_from_half_year(self) -> None:
        """With half-year observed, projection equals rate * remaining_days."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1810.0)]
        remaining = (_END - datetime.date(2025, 7, 1)).days
        rate = 1810.0 / 181
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        assert result.expected_kwh == pytest.approx(1810.0 + rate * remaining, rel=1e-6)

    def test_three_equal_zero_fractions_no_fraction_spread(self) -> None:
        """Equal zero fractions produce band from rate spread only, no fraction contribution."""
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),
            _r("2025-07-01", 1700.0),
        ]
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        # Band should be symmetric around expected
        upper = result.max_kwh - result.expected_kwh
        lower = result.expected_kwh - result.min_kwh
        assert upper == pytest.approx(lower, rel=1e-6)

    def test_band_width_equals_two_times_std_times_remaining(self) -> None:
        """Band = 2 * std * remaining_days when fractions are all zero."""
        readings = [
            _r("2025-01-01", 0.0),
            _r("2025-04-01", 900.0),  # 10/day for 90 days
            _r("2025-07-01", 1700.0),  # ~8.79/day for 91 days
        ]
        rate1 = 900.0 / 90
        rate2 = 800.0 / 91
        mean = (rate1 + rate2) / 2
        std = ((rate1 - mean) ** 2 + (rate2 - mean) ** 2) / 2
        import math

        std = math.sqrt(std)

        remaining = (_END - datetime.date(2025, 7, 1)).days
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        band = result.max_kwh - result.min_kwh
        assert band == pytest.approx(2 * std * remaining, rel=1e-6)

    def test_short_remaining_window(self) -> None:
        """Even a 10-day remaining window projects correctly."""
        readings = [_r("2025-01-01", 0.0), _r("2025-12-22", 3500.0)]
        remaining = (_END - datetime.date(2025, 12, 22)).days  # 10 days
        rate = 3500.0 / 355
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        assert result.projected_kwh == pytest.approx(rate * remaining, rel=1e-6)

    def test_zero_remaining_days(self) -> None:
        """No remaining days means zero projection."""
        readings = [_r("2025-01-01", 0.0), _r("2026-01-01", 3650.0)]
        result = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        assert result.projected_kwh == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Extensive tests: boiler_fraction = 1.0 (fully seasonal)
# ---------------------------------------------------------------------------


class TestBoilerFractionOne:
    """When boiler_fraction = 1.0 the entire load is seasonal.

    The projection must equal annual_total * window_weight_share, where
    annual_total = mean_daily_rate * 365 and window_weight_share is the sum
    of partial electricity weights across the remaining months.
    """

    def _compute_window_weight_share(
        self,
        start: datetime.date,
        end: datetime.date,
        weights: dict[int, float] | None = None,
    ) -> float:
        """Compute sum of partial electricity weights for [start, end)."""
        w = weights or _SEASONAL_WEIGHTS
        share = 0.0
        cur = start.replace(day=1)
        while cur < end.replace(day=1) or (cur.month == end.month and cur.year == end.year):
            y, m = cur.year, cur.month
            dim = calendar.monthrange(y, m)[1]
            ms = datetime.date(y, m, 1)
            me = datetime.date(y + 1, 1, 1) if m == 12 else datetime.date(y, m + 1, 1)
            eff_s = max(ms, start)
            eff_e = min(me, end)
            if eff_e > eff_s:
                share += w[m] * (eff_e - eff_s).days / dim
            cur = datetime.date(y + 1, 1, 1) if m == 12 else cur.replace(month=m + 1)
        return share

    def test_full_year_equals_rate_times_365(self) -> None:
        """Over a full calendar year, seasonal total = rate * 365 (weights sum to 1)."""
        readings = [_r("2025-01-01", 0.0), _r("2025-01-02", 10.0)]
        rate = 10.0
        result = _x(
            readings,
            start=datetime.date(2025, 1, 1),
            end=datetime.date(2026, 1, 1),
            floor=0.0,
            bf_min=1.0,
            bf_avg=1.0,
            bf_max=1.0,
        )
        # observed = 10, projected = rate * 365 * weight_share(Jan 2 -> Jan 1 next year)
        ws = self._compute_window_weight_share(datetime.date(2025, 1, 2), datetime.date(2026, 1, 1))
        assert result.projected_kwh == pytest.approx(rate * 365 * ws, rel=1e-6)

    def test_summer_window_less_than_linear(self) -> None:
        """A summer-only remaining window projects less than rate * days."""
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        rate = 900.0 / 90
        end = datetime.date(2025, 10, 1)
        remaining = (end - datetime.date(2025, 4, 1)).days
        result = _x(readings, end=end, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        linear = rate * remaining
        # Summer weights are below average → seasonal total < linear
        assert result.projected_kwh < linear
        # But still positive
        assert result.projected_kwh > 0

    def test_winter_window_more_than_linear(self) -> None:
        """A winter-only remaining window projects more than rate * days."""
        readings = [_r("2025-07-01", 0.0), _r("2025-10-01", 920.0)]
        rate = 920.0 / 92
        end = datetime.date(2026, 4, 1)
        remaining = (end - datetime.date(2025, 10, 1)).days
        result = _x(
            readings,
            start=datetime.date(2025, 7, 1),
            end=end,
            floor=0.0,
            bf_min=1.0,
            bf_avg=1.0,
            bf_max=1.0,
        )
        linear = rate * remaining
        # Winter weights are above average → seasonal total > linear
        assert result.projected_kwh > linear

    def test_projection_matches_manual_annualise_then_slice(self) -> None:
        """Projection equals annual_total * window_weight_share exactly."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-15", 1500.0)]
        delta_days = (datetime.date(2025, 6, 15) - datetime.date(2025, 1, 1)).days
        rate = 1500.0 / delta_days
        annual = rate * 365
        ws = self._compute_window_weight_share(datetime.date(2025, 6, 15), _END)
        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.projected_kwh == pytest.approx(annual * ws, rel=1e-6)

    def test_flat_weights_equals_linear(self) -> None:
        """With flat weights and bf=1.0, result equals linear (flat = uniform seasonal)."""
        readings = [_r("2025-01-01", 0.0), _r("2025-07-01", 1800.0)]
        remaining = (_END - datetime.date(2025, 7, 1)).days
        rate = 1800.0 / 181
        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0, weights=_FLAT_WEIGHTS)
        # Flat weights distribute uniformly, so seasonal = linear (approximately)
        assert result.projected_kwh == pytest.approx(rate * remaining, rel=0.01)

    def test_summer_ratio_matches_weight_share(self) -> None:
        """The ratio projected/linear should equal window_weight_share / (remaining/365)."""
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        rate = 900.0 / 90
        end = datetime.date(2025, 10, 1)
        remaining = (end - datetime.date(2025, 4, 1)).days
        ws = self._compute_window_weight_share(datetime.date(2025, 4, 1), end)
        result = _x(readings, end=end, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        # projected = rate * 365 * ws
        # linear    = rate * remaining
        # ratio     = 365 * ws / remaining
        expected_ratio = 365 * ws / remaining
        actual_ratio = result.projected_kwh / (rate * remaining)
        assert actual_ratio == pytest.approx(expected_ratio, rel=1e-6)

    def test_winter_ratio_above_one(self) -> None:
        """Winter window: seasonal/linear ratio > 1.0."""
        readings = [_r("2025-07-01", 0.0), _r("2025-10-01", 920.0)]
        rate = 920.0 / 92
        end = datetime.date(2026, 4, 1)
        remaining = (end - datetime.date(2025, 10, 1)).days
        result = _x(
            readings,
            start=datetime.date(2025, 7, 1),
            end=end,
            floor=0.0,
            bf_min=1.0,
            bf_avg=1.0,
            bf_max=1.0,
        )
        ratio = result.projected_kwh / (rate * remaining)
        assert ratio > 1.0

    def test_summer_ratio_below_one(self) -> None:
        """Summer window: seasonal/linear ratio < 1.0."""
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        end = datetime.date(2025, 10, 1)
        remaining = (end - datetime.date(2025, 4, 1)).days
        rate = 900.0 / 90
        result = _x(readings, end=end, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        ratio = result.projected_kwh / (rate * remaining)
        assert ratio < 1.0

    def test_observed_plus_projected_equals_expected(self) -> None:
        """The identity observed + projected = expected holds at bf=1.0."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.observed_kwh + result.projected_kwh == pytest.approx(result.expected_kwh, rel=1e-9)

    def test_min_max_bracket_expected(self) -> None:
        """min <= expected <= max at bf=1.0."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1200.0)]
        result = _x(readings, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.min_kwh <= result.expected_kwh <= result.max_kwh

    def test_zero_remaining_days(self) -> None:
        """No remaining days means zero projection even at bf=1.0."""
        readings = [_r("2025-01-01", 0.0), _r("2026-01-01", 3650.0)]
        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.projected_kwh == pytest.approx(0.0, abs=1e-9)

    def test_single_month_window(self) -> None:
        """Projection for a single remaining month matches that month's weight."""
        readings = [_r("2025-01-01", 0.0), _r("2025-12-01", 3300.0)]
        rate = 3300.0 / 334  # ~9.88/day
        # Remaining: Dec 1 -> Jan 1 = 31 days, weight = _SEASONAL_WEIGHTS[12]
        expected = rate * 365 * _SEASONAL_WEIGHTS[12]
        result = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        assert result.projected_kwh == pytest.approx(expected, rel=1e-6)


# ---------------------------------------------------------------------------
# Tests for intermediate boiler fractions (splitting base + boiler)
# ---------------------------------------------------------------------------


class TestBoilerFractionIntermediate:
    """Tests verifying the base+boiler split at partial boiler fractions."""

    def test_projection_between_linear_and_seasonal(self) -> None:
        """With bf=0.5, projection is between bf=0 (linear) and bf=1 (seasonal).

        For a summer-heavy remaining window, bf=1 < bf=0 (seasonal suppresses summer).
        So the intermediate value should be between the two extremes.
        """
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        end = datetime.date(2025, 10, 1)
        r_linear = _x(readings, end=end, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        r_seasonal = _x(readings, end=end, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        r_half = _x(readings, end=end, floor=0.0, bf_min=0.5, bf_avg=0.5, bf_max=0.5)
        lo = min(r_linear.projected_kwh, r_seasonal.projected_kwh)
        hi = max(r_linear.projected_kwh, r_seasonal.projected_kwh)
        assert lo <= r_half.projected_kwh <= hi

    def test_bf_zero_and_one_bound_all_intermediates(self) -> None:
        """For any bf in (0,1), projected is between bf=0 and bf=1."""
        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1500.0)]
        r0 = _x(readings, floor=0.0, bf_min=0.0, bf_avg=0.0, bf_max=0.0)
        r1 = _x(readings, floor=0.0, bf_min=1.0, bf_avg=1.0, bf_max=1.0)
        lo = min(r0.projected_kwh, r1.projected_kwh)
        hi = max(r0.projected_kwh, r1.projected_kwh)
        for bf in [0.1, 0.25, 0.5, 0.75, 0.9]:
            r = _x(readings, floor=0.0, bf_min=bf, bf_avg=bf, bf_max=bf)
            assert lo - 1e-9 <= r.projected_kwh <= hi + 1e-9, f"bf={bf}"

    def test_monotonic_in_summer_window(self) -> None:
        """In a summer window, higher bf -> lower projected (more suppressed)."""
        readings = [_r("2025-01-01", 0.0), _r("2025-04-01", 900.0)]
        end = datetime.date(2025, 10, 1)
        prev = None
        for bf in [0.0, 0.25, 0.5, 0.75, 1.0]:
            r = _x(readings, end=end, floor=0.0, bf_min=bf, bf_avg=bf, bf_max=bf)
            if prev is not None:
                assert r.projected_kwh <= prev + 1e-9, f"bf={bf}"
            prev = r.projected_kwh

    def test_monotonic_in_winter_window(self) -> None:
        """In a winter window, higher bf -> higher projected (more amplified)."""
        readings = [_r("2025-07-01", 0.0), _r("2025-10-01", 920.0)]
        end = datetime.date(2026, 4, 1)
        prev = None
        for bf in [0.0, 0.25, 0.5, 0.75, 1.0]:
            r = _x(
                readings,
                start=datetime.date(2025, 7, 1),
                end=end,
                floor=0.0,
                bf_min=bf,
                bf_avg=bf,
                bf_max=bf,
            )
            if prev is not None:
                assert r.projected_kwh >= prev - 1e-9, f"bf={bf}"
            prev = r.projected_kwh

    def test_decomposition_base_plus_boiler(self) -> None:
        """projected = base_rate*remaining + seasonal(boiler_rate) for any bf."""
        from nebenkosten_calc.electricity import _project_seasonal

        readings = [_r("2025-01-01", 0.0), _r("2025-06-01", 1500.0)]
        delta_days = (datetime.date(2025, 6, 1) - datetime.date(2025, 1, 1)).days
        mean_rate = 1500.0 / delta_days
        remaining = (_END - datetime.date(2025, 6, 1)).days
        bf = 0.65
        base_proj = mean_rate * (1 - bf) * remaining
        boiler_proj = _project_seasonal(datetime.date(2025, 6, 1), _END, mean_rate * bf, _SEASONAL_WEIGHTS)
        result = _x(readings, floor=0.0, bf_min=bf, bf_avg=bf, bf_max=bf)
        assert result.projected_kwh == pytest.approx(base_proj + boiler_proj, rel=1e-9)
