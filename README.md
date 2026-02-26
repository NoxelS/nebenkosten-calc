# nebenkosten-calc

[![Build status](https://img.shields.io/github/actions/workflow/status/NoxelS/nebenkosten-calc/main.yml?branch=main)](https://github.com/NoxelS/nebenkosten-calc/actions/workflows/main.yml?query=branch%3Amain)
[![License](https://img.shields.io/github/license/NoxelS/nebenkosten-calc)](https://img.shields.io/github/license/NoxelS/nebenkosten-calc)

Utility cost (Nebenkosten) calculator and forecaster for shared flats (WGs) in Germany. Reads meter readings from YAML files, forecasts annual electricity and district heating costs with confidence intervals, and generates a comprehensive PDF report.

![Forecast Chart](.github/forecast.png)

## What it does

- **Forecasts** full-year electricity and Fernwaerme consumption from partial meter readings
- **Compares** projected costs against contracted amounts (Abschlag) to estimate refunds or surcharges
- **Models uncertainty** with Min/Expected/Max bands that narrow as more readings are collected
- **Accounts for seasonality** -- heating via HDD weights (DWD/VDI 3807), electricity via cold-water inlet temperatures and boiler fraction scenarios
- **Splits costs** equally across tenants with per-person, per-month breakdowns
- **Outputs** CLI tables, a forecast chart (PNG), and a multi-page PDF report with explanatory text

## Quickstart

```bash
# Install dependencies
make install

# Copy and edit config/readings with your actual data
cp data/config.example.yaml data/config.yaml
cp data/readings.example.yaml data/readings.yaml

# Run the calculator
make calc
```

This produces:
- CLI output with forecast tables
- `forecast.png` -- consumption forecast chart
- `forecast_report.pdf` -- detailed PDF report

## Configuration

**`data/config.yaml`** defines your billing period, tariffs, and model parameters:

```yaml
billing_period:
  start: "2025-10-01"
tenants: 3

electricity:
  price_per_kwh: 0.30
  base_price_yearly: 120.00
  contracted_kwh: 3000
  boiler_fraction_min: 0.50
  boiler_fraction_avg: 0.70
  boiler_fraction_max: 0.85

heating:
  price_per_kwh: 0.18
  base_price_yearly: 200.00
  contracted_kwh: 12000
```

**`data/readings.yaml`** contains cumulative meter readings:

```yaml
electricity:
  - date: "2025-10-01"
    value: 10000.0
  - date: "2025-12-15"
    value: 10750.0

heating:
  - date: "2025-10-01"
    value: 5000.0
  - date: "2025-12-15"
    value: 7200.0
```

Add new entries whenever you read the meters. Values are cumulative (total kWh on the display).

## Development

```bash
make check          # Lint, format, type-check
make test           # Run tests with pytest
make test-parallel  # Run tests in parallel
make audit          # Security audit (bandit + pip-audit)
make help           # Show all available targets
```

## Project structure

```
nebenkosten_calc/
  config.py          # Config parsing and validation
  readings.py        # Meter reading parsing
  electricity.py     # Seasonal electricity forecast model
  heating.py         # HDD-based heating forecast model
  forecast.py        # Cost computation
  plot.py            # Matplotlib chart generation
  cli.py             # CLI entry point
  report_data.py     # Shared report dataclasses
  report.py          # PDF report generation (WeasyPrint)
  report_template.pug  # Pug template for the PDF
tests/               # 138 tests (unit, property-based)
data/
  config.example.yaml
  readings.example.yaml
```

## License

See [LICENSE](LICENSE) for details.
