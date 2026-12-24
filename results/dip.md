# Dip buying: FAIL

1993-11-12 to 2026-12-23, after costs. Price data `ad630a3fc076`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 0.51, benchmark 0.50 |
| Worst fall from a peak | pass | 15.1%, benchmark 55.2% |
| Both halves make money | pass | +228.9% then +94.3% |
| Nearby settings | pass | Sharpe 0.35 to 0.57, largest jump 0.15 |
| Costs at 0.20% | FAIL | Sharpe 0.13, benchmark 0.50 |
| Luck: deflated Sharpe | pass | 0.969 after 57 versions tried |
| Luck: random entry | pass | beats 99.7% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Dip buying | 5.8% | 6.5% | 15.1% | 0.51 |
| Benchmark (hold every ETF) | 10.6% | 18.7% | 55.2% | 0.50 |
| SPY only | 10.6% | 18.7% | 55.2% | 0.50 |
| Dip buying, 0.20% costs | 3.2% | 6.5% | 16.6% | 0.13 |
| Benchmark, 0.20% costs | 10.6% | 18.7% | 55.2% | 0.50 |

| RSI level to buy below | Sharpe |
| --- | --- |
| 5 | 0.35 |
| 10 | 0.51 |
| 15 | 0.57 |
| 20 | 0.54 |
