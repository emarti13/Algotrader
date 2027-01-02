# Turn of the month: FAIL

1993-02-01 to 2026-12-23, after costs. Price data `ad630a3fc076`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | FAIL | Sharpe 0.27, benchmark 0.50 |
| Worst fall from a peak | pass | 18.3%, benchmark 55.2% |
| Both halves make money | pass | +148.6% then +77.1% |
| Nearby settings | pass | Sharpe 0.21 to 0.27, largest jump 0.07 |
| Costs at 0.20% | FAIL | Sharpe -0.19, benchmark 0.50 |
| Luck: deflated Sharpe | FAIL | 0.703 after 57 versions tried |
| Luck: random entry | FAIL | beats 92.1% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| Turn of the month | 4.5% | 7.9% | 18.3% | 0.27 |
| Benchmark (hold every ETF) | 10.6% | 18.6% | 55.2% | 0.50 |
| SPY only | 10.6% | 18.6% | 55.2% | 0.50 |
| Turn of the month, 0.20% costs | 0.8% | 7.9% | 33.5% | -0.19 |
| Benchmark, 0.20% costs | 10.6% | 18.6% | 55.2% | 0.50 |

| Days held in the new month | Sharpe |
| --- | --- |
| 2 | 0.21 |
| 3 | 0.27 |
| 4 | 0.25 |
| 5 | 0.27 |
