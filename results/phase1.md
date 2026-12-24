# Phase 1 backtest: FAIL

2007-07-02 to 2026-12-23, after costs. Price data `095439f31435`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.37, benchmark 0.33 |
| Worst fall from a peak | pass | 15.1%, benchmark 49.2% |
| Both halves make money | pass | +24.3% then +79.0% |
| Nearby settings | pass | Sharpe 0.32 to 0.45, largest jump 0.08 |
| Costs at 0.20% | pass | Sharpe 0.33, benchmark 0.33 |
| Luck: deflated Sharpe | FAIL | 0.914 after 7 versions tried |
| Luck: random entry | FAIL | beats 73.4% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Trend rule | 4.2% | 8.1% | 15.1% | 0.37 |
| Benchmark (hold all five) | 5.4% | 14.9% | 49.2% | 0.33 |
| SPY only | 10.4% | 19.7% | 55.2% | 0.53 |
| Trend rule, 0.20% costs | 3.9% | 8.1% | 15.2% | 0.33 |
| Benchmark, 0.20% costs | 5.3% | 14.9% | 49.3% | 0.33 |

| Months in average | Sharpe |
| --- | --- |
| 6 | 0.40 |
| 7 | 0.45 |
| 8 | 0.38 |
| 9 | 0.44 |
| 10 | 0.37 |
| 11 | 0.32 |
| 12 | 0.40 |
