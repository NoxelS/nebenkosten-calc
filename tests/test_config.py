"""Tests for config loading and validation."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from nebenkosten_calc.config import load_config


def _write_config(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "config.yaml"
    p.write_text(textwrap.dedent(content))
    return p


VALID_CONFIG = """
    billing_period:
      start: "2025-01-01"
    tenants: 3
    electricity:
      price_per_kwh: 0.2596
      base_price_yearly: 161.60
      variance_floor_pct: 5.0
      contracted_kwh: 3500
      boiler_fraction_min: 0.60
      boiler_fraction_avg: 0.75
      boiler_fraction_max: 0.85
    heating:
      price_per_kwh: 0.1829
      base_price_yearly: 234.58
      variance_floor_pct: 10.0
      contracted_kwh: 15360
    hdd_weights:
      january:   0.170
      february:  0.150
      march:     0.120
      april:     0.070
      may:       0.030
      june:      0.005
      july:      0.003
      august:    0.003
      september: 0.029
      october:   0.080
      november:  0.130
      december:  0.160
    cold_water_temps:
      january:    7.0
      february:   7.0
      march:      9.0
      april:     11.0
      may:       13.0
      june:      15.0
      july:      17.0
      august:    17.0
      september: 14.0
      october:   12.0
      november:   9.0
      december:   7.5
"""


class TestLoadConfigValid:
    def test_billing_period_parsed(self, tmp_path: Path) -> None:
        import datetime

        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.billing_start == datetime.date(2025, 1, 1)
        assert cfg.billing_end == datetime.date(2026, 1, 1)

    def test_tenants(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.tenants == 3

    def test_electricity_prices(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.electricity.price_per_kwh == pytest.approx(0.2596)
        assert cfg.electricity.base_price_yearly == pytest.approx(161.60)
        assert cfg.electricity.variance_floor_pct == pytest.approx(5.0)
        assert cfg.electricity.contracted_kwh == pytest.approx(3500.0)

    def test_boiler_fractions_parsed(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.electricity.boiler_fraction_min == pytest.approx(0.60)
        assert cfg.electricity.boiler_fraction_avg == pytest.approx(0.75)
        assert cfg.electricity.boiler_fraction_max == pytest.approx(0.85)

    def test_boiler_fractions_ordering(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.electricity.boiler_fraction_min <= cfg.electricity.boiler_fraction_avg
        assert cfg.electricity.boiler_fraction_avg <= cfg.electricity.boiler_fraction_max

    def test_heating_prices(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.heating.price_per_kwh == pytest.approx(0.1829)
        assert cfg.heating.base_price_yearly == pytest.approx(234.58)
        assert cfg.heating.contracted_kwh == pytest.approx(15360.0)

    def test_hdd_weights_normalised(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        total = sum(cfg.hdd_weights.values())
        assert total == pytest.approx(1.0)

    def test_hdd_weights_all_twelve_months(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert set(cfg.hdd_weights.keys()) == set(range(1, 13))

    def test_cold_water_temps_all_twelve_months(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert set(cfg.cold_water_temps.keys()) == set(range(1, 13))

    def test_cold_water_temps_values(self, tmp_path: Path) -> None:
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        assert cfg.cold_water_temps[1] == pytest.approx(7.0)  # January
        assert cfg.cold_water_temps[7] == pytest.approx(17.0)  # July (warmest)

    def test_electricity_weights_derived(self, tmp_path: Path) -> None:
        """electricity_weights are derived from cold_water_temps and sum to 1.0."""
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        total = sum(cfg.electricity_weights.values())
        assert total == pytest.approx(1.0, rel=1e-9)
        assert set(cfg.electricity_weights.keys()) == set(range(1, 13))

    def test_electricity_weights_winter_gt_summer(self, tmp_path: Path) -> None:
        """Winter months should carry more boiler weight than summer months."""
        cfg = load_config(_write_config(tmp_path, VALID_CONFIG))
        jan = cfg.electricity_weights[1]
        jul = cfg.electricity_weights[7]
        assert jan > jul

    def test_billing_end_leap_year(self, tmp_path: Path) -> None:
        """Billing start 2024-01-01 should end at 2025-01-01 (leap year handled)."""
        import datetime

        content = VALID_CONFIG.replace('"2025-01-01"', '"2024-01-01"')
        cfg = load_config(_write_config(tmp_path, content))
        assert cfg.billing_end == datetime.date(2025, 1, 1)


class TestLoadConfigErrors:
    def test_file_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_config(tmp_path / "nonexistent.yaml")

    def test_missing_billing_period(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("billing_period:", "# billing_period:")
        lines = [ln for ln in content.splitlines() if "start:" not in ln]
        p = _write_config(tmp_path, "\n".join(lines))
        with pytest.raises(ValueError, match="billing_period"):
            load_config(p)

    def test_missing_tenants(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("tenants: 3", "")
        with pytest.raises(ValueError, match="tenants"):
            load_config(_write_config(tmp_path, content))

    def test_zero_tenants(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("tenants: 3", "tenants: 0")
        with pytest.raises(ValueError, match="tenants"):
            load_config(_write_config(tmp_path, content))

    def test_negative_price(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("price_per_kwh: 0.2596", "price_per_kwh: -1.0")
        with pytest.raises((ValueError, TypeError)):
            load_config(_write_config(tmp_path, content))

    def test_invalid_date_format(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace('"2025-01-01"', '"01/01/2025"')
        with pytest.raises(ValueError, match="ISO date"):
            load_config(_write_config(tmp_path, content))

    def test_missing_hdd_month(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("january:   0.170", "")
        with pytest.raises(ValueError, match="january"):
            load_config(_write_config(tmp_path, content))

    def test_missing_contracted_kwh(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("contracted_kwh: 3500", "")
        with pytest.raises(ValueError, match="contracted_kwh"):
            load_config(_write_config(tmp_path, content))

    def test_missing_boiler_fraction_min(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("boiler_fraction_min: 0.60", "boiler_fraction_min:")
        with pytest.raises(ValueError, match="boiler_fraction_min"):
            load_config(_write_config(tmp_path, content))

    def test_missing_boiler_fraction_avg(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("boiler_fraction_avg: 0.75", "boiler_fraction_avg:")
        with pytest.raises(ValueError, match="boiler_fraction_avg"):
            load_config(_write_config(tmp_path, content))

    def test_missing_boiler_fraction_max(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("boiler_fraction_max: 0.85", "boiler_fraction_max:")
        with pytest.raises(ValueError, match="boiler_fraction_max"):
            load_config(_write_config(tmp_path, content))

    def test_boiler_fraction_above_one_rejected(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("boiler_fraction_max: 0.85", "boiler_fraction_max: 1.5")
        with pytest.raises(ValueError, match="boiler_fraction_max"):
            load_config(_write_config(tmp_path, content))

    def test_boiler_fraction_ordering_violated(self, tmp_path: Path) -> None:
        """min > avg should raise a ValueError."""
        content = VALID_CONFIG.replace("boiler_fraction_min: 0.60", "boiler_fraction_min: 0.90")
        with pytest.raises(ValueError, match="min ≤ avg ≤ max"):
            load_config(_write_config(tmp_path, content))

    def test_missing_cold_water_month(self, tmp_path: Path) -> None:
        content = VALID_CONFIG.replace("january:    7.0", "january:")
        with pytest.raises(ValueError, match="january"):
            load_config(_write_config(tmp_path, content))

    def test_cold_water_temp_at_or_above_target_rejected(self, tmp_path: Path) -> None:
        """A cold-water temperature ≥ 50 °C (the hot-water target) must be rejected."""
        content = VALID_CONFIG.replace("july:      17.0", "july:      50.0")
        with pytest.raises(ValueError, match=r"cold_water_temps\.july"):
            load_config(_write_config(tmp_path, content))
