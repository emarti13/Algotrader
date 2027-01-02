# Trend rule, 15 markets: FAIL

2007-07-02 to 2026-12-23, after costs. Price data `c341bf750120`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.44, benchmark 0.36 |
| Worst fall from a peak | pass | 12.5%, benchmark 37.9% |
| Both halves make money | pass | +27.9% then +79.2% |
| Nearby settings | pass | Sharpe 0.40 to 0.49, largest jump 0.06 |
| Costs at 0.20% | pass | Sharpe 0.40, benchmark 0.35 |
| Luck: deflated Sharpe | FAIL | 0.946 after 21 versions tried |
| Luck: random entry | FAIL | beats 85.9% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Trend rule, 15 markets | 4.4% | 7.0% | 12.5% | 0.44 |
| Benchmark (hold every ETF) | 5.2% | 12.1% | 37.9% | 0.36 |
| SPY only | 10.4% | 19.7% | 55.2% | 0.53 |
| Trend rule, 15 markets, 0.20% costs | 4.0% | 7.0% | 13.9% | 0.40 |
| Benchmark, 0.20% costs | 5.1% | 12.1% | 37.9% | 0.35 |

| Months looked back | Sharpe |
| --- | --- |
| 6 | 0.43 |
| 7 | 0.49 |
| 8 | 0.43 |
| 9 | 0.46 |
| 10 | 0.44 |
| 11 | 0.40 |
| 12 | 0.43 |
