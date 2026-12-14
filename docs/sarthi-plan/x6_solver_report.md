# X6 Smart Buy Solver Spike Report (Phase 6 / P6-3)

## Decision: **KEEP `SMART_BUY_SOLVER=greedy` ACTIVE (Prototype MILP Built & Deferred)**

### Environment Observation
- Local runtime: Python `3.14.2` on Windows (`venv`).
- Optional optimization packages: `scipy` = **not installed**, `ortools` = **not installed**.
- Per Phase 6 guardrails: *"if wheels fail on Python 3.14, STOP and keep greedy oracle active."* No packages were force-installed.

### What Was Built & Measured
1. **Correctness Oracle (`app/services/smart_buy_engine.py`):**
   - Deterministic Two-Pass Constrained Priority-Knapsack in pure `Decimal`.
   - Enforces MOQ, `pack_size_multiple`, supplier `min_order_value_inr`, `delivery_fee_inr`, and hard post-check `recommended_spend_inr <= budget_inr`.
   - Trades off lead time against unit cost via stockout & EWMA reliability penalties so urgent SKUs pick fast reliable suppliers over cheaper slow suppliers.
2. **X6 Prototype (`app/services/smart_buy_milp.py`):**
   - Integer-paise (`int(amount * 100)`) MILP formulation (`scipy.optimize.milp` / HiGHS) with supplier activation binary variables for `delivery_fee_inr` and `min_order_value_inr`, plus mandatory `Decimal` `<= budget_inr` post-verification.
   - Falls back cleanly via `SolverUnavailableError` to Greedy whenever `scipy` is absent.
### 3. 20-Store Deterministic Fixture Benchmark (`scripts/benchmark_smart_buy.py`)
- `fixture_stores`: `20`
- `budget_invariant_failures`: `0` (`recommended_spend_inr <= budget_inr` passed on 20/20 stores & 100/100 randomized property fixtures)
- `greedy_max_ms`: `1.56 ms` (well below `150 ms` latency budget)
- `greedy_avg_util_pct`: `93.27%`
- `milp_available`: `False` (`scipy` / `ortools` not installed in Python `3.14.2` runtime)
- `milp_max_ms`: `None` (no fabricated numbers; MILP prototype ready behind `SMART_BUY_SOLVER=milp` when `scipy` is available)
- `decision`: **`KEEP_GREEDY_ORACLE`**
