# Architecture

- L0 Reference data
- L1 Ingestion
- L2 Data quality and storage
- L3 Derived bars and features
- L4 Strategy signals
- L5 Execution and accounting
- L6 Validation and critique
- L7 Reports

**timeframes are data, not code**. A timeframe carries a positive multiplier and a unit (s, m, h, D, W or M). Aggregation uses the effective exchange session calendar.

**strategies are plugins, not engine branches**. Plugins consume information available at the decision timestamp. Close-derived signals first become eligible to fill at the following bar's open.

Market assumptions belong in effective-dated configuration or reference records. The initial configuration tables are empty.
