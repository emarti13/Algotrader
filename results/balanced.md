# Risk balancing: FAIL

2007-08-01 to 2026-12-23, after costs. Price data `b776d2f4333e`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.36, benchmark 0.33 |
| Worst fall from a peak | FAIL | 31.3%, benchmark 49.2% |
| Both halves make money | pass | +40.4% then +71.2% |
| Nearby settings | pass | Sharpe 0.36 to 0.38, largest jump 0.01 |
| Costs at 0.20% | FAIL | Sharpe 0.35, benchmark 0.33 |
| Luck: deflated Sharpe | FAIL | 0.782 after 57 versions tried |
| Luck: random entry | FAIL | beats 16.4% of 232 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Risk balancing | 4.6% | 9.8% | 31.3% | 0.36 |
| Benchmark (hold every ETF) | 5.5% | 14.9% | 49.2% | 0.33 |
| SPY only | 10.7% | 19.8% | 55.2% | 0.54 |
| Risk balancing, 0.20% costs | 4.6% | 9.8% | 31.3% | 0.35 |
| Benchmark, 0.20% costs | 5.4% | 14.9% | 49.3% | 0.33 |

| Months looked back | Sharpe |
| --- | --- |
| 6 | 0.38 |
| 7 | 0.37 |
| 8 | 0.37 |
| 9 | 0.36 |
| 10 | 0.36 |
| 11 | 0.36 |
| 12 | 0.36 |
