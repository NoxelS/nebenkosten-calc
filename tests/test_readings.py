"""Tests for readings loading and validation."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from nebenkosten_calc.readings import Reading, load_readings


def _write_readings(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "readings.yaml"
    p.write_text(textwrap.dedent(content))
    return p


VALID_READINGS = """
    electricity:
      - date: "2025-01-01"
        value: 1000.0
      - date: "2025-06-01"
        value: 1500.0
    heating:
      - date: "2025-01-01"
        value: 0.0
      - date: "2025-04-01"
        value: 3000.0
"""


class TestLoadReadingsValid:
    def test_electricity_parsed(self, tmp_path: Path) -> None:
        import datetime

        r = load_readings(_write_readings(tmp_path, VALID_READINGS))
        assert len(r.electricity) == 2
        assert r.electricity[0] == Reading(date=datetime.date(2025, 1, 1), value=1000.0)
        assert r.electricity[1] == Reading(date=datetime.date(2025, 6, 1), value=1500.0)

    def test_heating_parsed(self, tmp_path: Path) -> None:
        import datetime

        r = load_readings(_write_readings(tmp_path, VALID_READINGS))
        assert len(r.heating) == 2
        assert r.heating[0].date == datetime.date(2025, 1, 1)

    def test_single_reading_accepted(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
                value: 0.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        r = load_readings(_write_readings(tmp_path, content))
        assert len(r.electricity) == 1

    def test_multiple_readings(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
                value: 100.0
              - date: "2025-03-01"
                value: 200.0
              - date: "2025-06-01"
                value: 350.0
              - date: "2025-09-01"
                value: 500.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        r = load_readings(_write_readings(tmp_path, content))
        assert len(r.electricity) == 4


class TestLoadReadingsErrors:
    def test_file_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_readings(tmp_path / "nonexistent.yaml")

    def test_missing_electricity_section(self, tmp_path: Path) -> None:
        content = """
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="electricity"):
            load_readings(_write_readings(tmp_path, content))

    def test_missing_heating_section(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="heating"):
            load_readings(_write_readings(tmp_path, content))

    def test_out_of_order_dates(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-06-01"
                value: 1500.0
              - date: "2025-01-01"
                value: 1000.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="ascending date order"):
            load_readings(_write_readings(tmp_path, content))

    def test_duplicate_dates(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
                value: 1000.0
              - date: "2025-01-01"
                value: 1100.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="ascending date order"):
            load_readings(_write_readings(tmp_path, content))

    def test_decreasing_meter_value(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
                value: 1500.0
              - date: "2025-06-01"
                value: 1000.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="non-decreasing"):
            load_readings(_write_readings(tmp_path, content))

    def test_invalid_date_format(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "01-01-2025"
                value: 1000.0
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="ISO format"):
            load_readings(_write_readings(tmp_path, content))

    def test_missing_value_field(self, tmp_path: Path) -> None:
        content = """
            electricity:
              - date: "2025-01-01"
            heating:
              - date: "2025-01-01"
                value: 0.0
        """
        with pytest.raises(ValueError, match="value"):
            load_readings(_write_readings(tmp_path, content))
