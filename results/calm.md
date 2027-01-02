# Volatility control: FAIL

1993-05-03 to 2026-12-23, after costs. Price data `ad630a3fc076`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.56, benchmark 0.50 |
| Worst fall from a peak | FAIL | 34.1%, benchmark 55.2% |
| Both halves make money | pass | +218.3% then +482.8% |
| Nearby settings | pass | Sharpe 0.51 to 0.56, largest jump 0.04 |
| Costs at 0.20% | FAIL | Sharpe 0.54, benchmark 0.50 |
| Luck: deflated Sharpe | pass | 0.986 after 57 versions tried |
| Luck: random entry | FAIL | beats 94.8% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Volatility control | 9.1% | 12.3% | 34.1% | 0.56 |
| Benchmark (hold every ETF) | 10.7% | 18.6% | 55.2% | 0.50 |
| SPY only | 10.7% | 18.6% | 55.2% | 0.50 |
| Volatility control, 0.20% costs | 8.8% | 12.3% | 34.8% | 0.54 |
| Benchmark, 0.20% costs | 10.7% | 18.6% | 55.2% | 0.50 |

| Days of volatility measured | Sharpe |
| --- | --- |
| 10 | 0.53 |
| 21 | 0.56 |
| 42 | 0.52 |
| 63 | 0.51 |
