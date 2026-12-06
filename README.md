# IndiaBT

IndiaBT is a Python backtesting engine under construction for NSE/BSE equities, index and stock derivatives, and MCX commodities. P-1 provides packaging, diagnostics and release checks.

## Layers

L0 Reference data → L1 Ingestion → L2 Data quality and storage → L3 Derived bars and features → L4 Strategy signals → L5 Execution and accounting → L6 Validation and critique → L7 Reports

## Development

Use Python 3.11 or newer. Create a virtual environment with `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on POSIX shells.

```sh
python -m pip install -e ".[dev]"
python -m pytest -q
python scripts/verify.py --phase P-1
```

Enable once with: git config core.hooksPath .githooks

## Build phases

- [x] P-1 Repository skeleton
- [x] P0
- [ ] P1
- [ ] P2
- [ ] P3
- [ ] P4
- [ ] P5
- [ ] P6
- [ ] P7
- [ ] P8
- [ ] P9
- [ ] P10
- [ ] P11
