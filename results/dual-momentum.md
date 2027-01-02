# Dual momentum: FAIL

2004-10-01 to 2026-12-23, after costs. Price data `bf5a5542c2a6`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.48, benchmark 0.45 |
| Worst fall from a peak | FAIL | 33.7%, benchmark 41.7% |
| Both halves make money | pass | +163.8% then +133.4% |
| Nearby settings | pass | Sharpe 0.35 to 0.54, largest jump 0.18 |
| Costs at 0.20% | FAIL | Sharpe 0.45, benchmark 0.45 |
| Luck: deflated Sharpe | FAIL | 0.923 after 57 versions tried |
| Luck: random entry | FAIL | beats 83.1% of 266 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Dual momentum | 8.5% | 15.6% | 33.7% | 0.48 |
| Benchmark (hold every ETF) | 7.1% | 12.8% | 41.7% | 0.45 |
| SPY only | 10.8% | 18.8% | 55.2% | 0.54 |
| Dual momentum, 0.20% costs | 8.0% | 15.6% | 33.7% | 0.45 |
| Benchmark, 0.20% costs | 7.0% | 12.8% | 41.8% | 0.45 |

| Months looked back | Sharpe |
| --- | --- |
| 6 | 0.37 |
| 7 | 0.54 |
| 8 | 0.40 |
| 9 | 0.35 |
| 10 | 0.49 |
| 11 | 0.49 |
| 12 | 0.48 |
