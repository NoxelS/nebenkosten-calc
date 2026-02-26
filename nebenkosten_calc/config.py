"""Load and validate configuration from a YAML file."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


@dataclass(frozen=True)
class ElectricityConfig:
    price_per_kwh: float  # €/kWh
    base_price_yearly: float  # €/year
    variance_floor_pct: float  # minimum ± % band
    contracted_kwh: float  # full-year kWh currently billed/budgeted for
    boiler_fraction_min: float  # lower-bound boiler fraction (0-1); used for min scenario
    boiler_fraction_avg: float  # central-estimate boiler fraction (0-1); used for expected scenario
    boiler_fraction_max: float  # upper-bound boiler fraction (0-1); used for max scenario


@dataclass(frozen=True)
class HeatingConfig:
    price_per_kwh: float  # €/kWh (Fernwärme Arbeitspreis)
    base_price_yearly: float  # €/year
    variance_floor_pct: float  # minimum ± % band
    contracted_kwh: float  # full-year kWh currently billed/budgeted for


@dataclass(frozen=True)
class Config:
    billing_start: datetime.date
    billing_end: datetime.date  # billing_start + 12 months (exclusive end)
    tenants: int
    electricity: ElectricityConfig
    heating: HeatingConfig
    hdd_weights: dict[int, float]  # month number (1-12) -> normalised weight
    cold_water_temps: dict[int, float]  # month number (1-12) -> °C inlet temperature
    electricity_weights: dict[int, float]  # month number (1-12) -> normalised seasonal boiler weight


def _require(mapping: dict[str, Any], key: str, context: str) -> Any:
    if key not in mapping:
        raise ValueError(f"Missing required key '{key}' in {context}")
    return mapping[key]


def _require_positive_float(value: Any, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{name}' must be a number, got {value!r}") from exc
    if v < 0:
        raise ValueError(f"'{name}' must be non-negative, got {v}")
    return v


def _parse_electricity(raw: dict[str, Any]) -> ElectricityConfig:
    def _bf(key: str) -> float:
        v = _require_positive_float(_require(raw, key, "electricity"), f"electricity.{key}")
        if v > 1.0:
            raise ValueError(f"'electricity.{key}' must be between 0 and 1, got {v}")
        return v

    bf_min = _bf("boiler_fraction_min")
    bf_avg = _bf("boiler_fraction_avg")
    bf_max = _bf("boiler_fraction_max")

    if not (bf_min <= bf_avg <= bf_max):
        raise ValueError(f"boiler fractions must satisfy min ≤ avg ≤ max, got min={bf_min}, avg={bf_avg}, max={bf_max}")

    return ElectricityConfig(
        price_per_kwh=_require_positive_float(
            _require(raw, "price_per_kwh", "electricity"), "electricity.price_per_kwh"
        ),
        base_price_yearly=_require_positive_float(
            _require(raw, "base_price_yearly", "electricity"), "electricity.base_price_yearly"
        ),
        variance_floor_pct=_require_positive_float(
            _require(raw, "variance_floor_pct", "electricity"), "electricity.variance_floor_pct"
        ),
        contracted_kwh=_require_positive_float(
            _require(raw, "contracted_kwh", "electricity"), "electricity.contracted_kwh"
        ),
        boiler_fraction_min=bf_min,
        boiler_fraction_avg=bf_avg,
        boiler_fraction_max=bf_max,
    )


def _parse_heating(raw: dict[str, Any]) -> HeatingConfig:
    return HeatingConfig(
        price_per_kwh=_require_positive_float(_require(raw, "price_per_kwh", "heating"), "heating.price_per_kwh"),
        base_price_yearly=_require_positive_float(
            _require(raw, "base_price_yearly", "heating"), "heating.base_price_yearly"
        ),
        variance_floor_pct=_require_positive_float(
            _require(raw, "variance_floor_pct", "heating"), "heating.variance_floor_pct"
        ),
        contracted_kwh=_require_positive_float(_require(raw, "contracted_kwh", "heating"), "heating.contracted_kwh"),
    )


def _parse_hdd_weights(raw: dict[str, Any]) -> dict[int, float]:
    weights: dict[int, float] = {}
    for i, month in enumerate(_MONTHS, start=1):
        if month not in raw:
            raise ValueError(f"Missing HDD weight for month '{month}'")
        weights[i] = _require_positive_float(raw[month], f"hdd_weights.{month}")

    total = sum(weights.values())
    if total == 0:
        raise ValueError("HDD weights must not all be zero")

    # Normalise so weights sum to 1.0
    return {k: v / total for k, v in weights.items()}


_HOT_WATER_TARGET_TEMP = 50.0  # °C — standard Legionella-safe delivery temperature


def _parse_cold_water_temps(raw: dict[str, Any]) -> dict[int, float]:
    """Parse and validate monthly cold-water inlet temperatures (°C)."""
    temps: dict[int, float] = {}
    for i, month in enumerate(_MONTHS, start=1):
        if month not in raw:
            raise ValueError(f"Missing cold_water_temps entry for month '{month}'")
        temp = _require_positive_float(raw[month], f"cold_water_temps.{month}")
        if temp >= _HOT_WATER_TARGET_TEMP:
            raise ValueError(
                f"'cold_water_temps.{month}' must be below hot-water target ({_HOT_WATER_TARGET_TEMP} °C), got {temp}"
            )
        temps[i] = temp
    return temps


def _derive_electricity_weights(cold_water_temps: dict[int, float]) -> dict[int, float]:
    """Derive normalised monthly electricity (boiler) weights from cold-water temperatures.

    weight[m] proportional to (hot_water_target_temp - cold_water_temp[m])

    Higher weight in winter (colder inlet → more energy needed to reach target temp).
    Normalised so all 12 monthly weights sum to 1.0.
    """
    raw_weights = {m: _HOT_WATER_TARGET_TEMP - t for m, t in cold_water_temps.items()}
    total = sum(raw_weights.values())
    return {m: w / total for m, w in raw_weights.items()}


def load_config(path: str | Path) -> Config:
    """Load and validate configuration from a YAML file.

    Args:
        path: Path to the YAML config file.

    Returns:
        Validated Config dataclass.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If required keys are missing or values are invalid.
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open() as fh:
        raw = yaml.safe_load(fh)

    if not isinstance(raw, dict):
        raise TypeError("Config file must contain a YAML mapping at the top level")

    # Billing period
    bp_raw = _require(raw, "billing_period", "config")
    start_str = str(_require(bp_raw, "start", "billing_period"))
    try:
        billing_start = datetime.date.fromisoformat(start_str)
    except ValueError as exc:
        raise ValueError(f"billing_period.start must be ISO date (YYYY-MM-DD), got {start_str!r}") from exc

    # End = exactly 12 months later (handles leap years correctly)
    billing_end = billing_start.replace(year=billing_start.year + 1)

    # Tenants
    tenants_raw = _require(raw, "tenants", "config")
    try:
        tenants = int(tenants_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'tenants' must be an integer, got {tenants_raw!r}") from exc
    if tenants < 1:
        raise ValueError(f"'tenants' must be at least 1, got {tenants}")

    electricity = _parse_electricity(_require(raw, "electricity", "config"))
    heating = _parse_heating(_require(raw, "heating", "config"))
    hdd_weights = _parse_hdd_weights(_require(raw, "hdd_weights", "config"))
    cold_water_temps = _parse_cold_water_temps(_require(raw, "cold_water_temps", "config"))
    electricity_weights = _derive_electricity_weights(cold_water_temps)

    return Config(
        billing_start=billing_start,
        billing_end=billing_end,
        tenants=tenants,
        electricity=electricity,
        heating=heating,
        hdd_weights=hdd_weights,
        cold_water_temps=cold_water_temps,
        electricity_weights=electricity_weights,
    )
