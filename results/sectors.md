# Sector momentum: FAIL

2000-01-03 to 2026-12-23, after costs. Price data `dfae2b5e46d3`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | FAIL | Sharpe 0.41, benchmark 0.45 |
| Worst fall from a peak | FAIL | 31.2%, benchmark 53.3% |
| Both halves make money | pass | +61.1% then +351.6% |
| Nearby settings | pass | Sharpe 0.36 to 0.53, largest jump 0.12 |
| Costs at 0.20% | FAIL | Sharpe 0.36, benchmark 0.45 |
| Luck: deflated Sharpe | FAIL | 0.879 after 57 versions tried |
| Luck: random entry | FAIL | beats 66.9% of 323 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Sector momentum | 7.6% | 16.7% | 31.2% | 0.41 |
| Benchmark (hold every ETF) | 8.9% | 18.1% | 53.3% | 0.45 |
| SPY only | 8.1% | 19.3% | 55.2% | 0.40 |
| Sector momentum, 0.20% costs | 6.8% | 16.7% | 32.3% | 0.36 |
| Benchmark, 0.20% costs | 8.9% | 18.1% | 53.4% | 0.45 |

| Months looked back | Sharpe |
| --- | --- |
| 6 | 0.36 |
| 7 | 0.42 |
| 8 | 0.49 |
| 9 | 0.42 |
| 10 | 0.41 |
| 11 | 0.53 |
| 12 | 0.41 |
