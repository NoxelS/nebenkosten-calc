"""Load and validate meter readings from a YAML file."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Reading:
    date: datetime.date
    value: float  # cumulative kWh on the meter


@dataclass(frozen=True)
class Readings:
    electricity: list[Reading]
    heating: list[Reading]


def _parse_single_reading(i: int, entry: Any, label: str) -> Reading:
    """Parse and validate a single reading entry dict."""
    if not isinstance(entry, dict):
        raise TypeError(f"Entry {i} in '{label}' must be a mapping")

    date_raw = entry.get("date")
    if date_raw is None:
        raise ValueError(f"Entry {i} in '{label}' is missing 'date'")

    try:
        date = datetime.date.fromisoformat(str(date_raw))
    except ValueError as exc:
        raise ValueError(f"Entry {i} in '{label}': 'date' must be ISO format (YYYY-MM-DD), got {date_raw!r}") from exc

    value_raw = entry.get("value")
    if value_raw is None:
        raise ValueError(f"Entry {i} in '{label}' is missing 'value'")

    try:
        value = float(value_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Entry {i} in '{label}': 'value' must be a number, got {value_raw!r}") from exc

    return Reading(date=date, value=value)


def _validate_reading_order(readings: list[Reading], label: str) -> None:
    """Validate chronological order and non-decreasing meter values."""
    for i in range(1, len(readings)):
        if readings[i].date <= readings[i - 1].date:
            raise ValueError(
                f"Readings in '{label}' must be in strictly ascending date order: "
                f"{readings[i - 1].date} followed by {readings[i].date}"
            )

    for i in range(1, len(readings)):
        if readings[i].value < readings[i - 1].value:
            raise ValueError(
                f"Meter values in '{label}' must be non-decreasing (cumulative): "
                f"{readings[i - 1].value} followed by {readings[i].value} on {readings[i].date}"
            )


def _parse_reading_list(raw: list[Any], label: str) -> list[Reading]:
    if not isinstance(raw, list):
        raise TypeError(f"'{label}' must be a list, got {type(raw).__name__}")

    readings = [_parse_single_reading(i, entry, label) for i, entry in enumerate(raw)]
    _validate_reading_order(readings, label)
    return readings


def load_readings(path: str | Path) -> Readings:
    """Load and validate meter readings from a YAML file.

    Args:
        path: Path to the readings YAML file.

    Returns:
        Validated Readings dataclass.

    Raises:
        FileNotFoundError: If the readings file does not exist.
        ValueError: If required keys are missing, dates are out of order, or values decrease.
    """
    readings_path = Path(path)
    if not readings_path.exists():
        raise FileNotFoundError(f"Readings file not found: {readings_path}")

    with readings_path.open() as fh:
        raw = yaml.safe_load(fh)

    if not isinstance(raw, dict):
        raise TypeError("Readings file must contain a YAML mapping at the top level")

    electricity_raw = raw.get("electricity")
    if electricity_raw is None:
        raise ValueError("Readings file is missing the 'electricity' section")

    heating_raw = raw.get("heating")
    if heating_raw is None:
        raise ValueError("Readings file is missing the 'heating' section")

    electricity = _parse_reading_list(electricity_raw, "electricity")
    heating = _parse_reading_list(heating_raw, "heating")

    if len(electricity) < 1:
        raise ValueError("At least one electricity reading is required")
    if len(heating) < 1:
        raise ValueError("At least one heating reading is required")

    return Readings(electricity=electricity, heating=heating)
