# All rules in equal parts: FAIL

2007-08-01 to 2026-12-23, after costs. Price data `73277ecf8c19`.

| Check | Result | Detail |
| --- | --- | --- |
| Return for risk | pass | Sharpe 1.04, benchmark 0.75 |
| Worst fall from a peak | pass | 17.4%, benchmark 48.5% |
| Both halves make money | pass | +178.6% then +237.3% |
| Nearby settings | FAIL | Sharpe 0.55 to 1.10, largest jump 0.49 |
| Costs at 0.20% (Bitcoin 1.00%) | pass | Sharpe 0.92, benchmark 0.72 |
| Luck: deflated Sharpe | FAIL | 0.874 after 76 versions tried; 0.973 without the Bitcoin-only versions, for information |
| Luck: random entry | pass | beats 98.2% of 1000 random runs |

| Portfolio | Return a year | Volatility | Worst fall | Sharpe |
| --- | --- | --- | --- | --- |
| All rules in equal parts | 12.3% | 10.1% | 17.4% | 1.04 |
| Benchmark (same ETFs and shares, no timing) | 14.0% | 17.4% | 48.5% | 0.75 |
| SPY only | 10.7% | 19.8% | 55.2% | 0.54 |
| All rules in equal parts, 0.20% (Bitcoin 1.00%) costs | 10.9% | 10.1% | 17.6% | 0.92 |
| Benchmark, 0.20% (Bitcoin 1.00%) costs | 13.4% | 17.4% | 48.7% | 0.72 |

| Rule left out | Sharpe |
| --- | --- |
| none | 1.04 |
| trend | 1.07 |
| strongest | 1.09 |
| trend-wide | 1.05 |
| dip | 1.04 |
| month-turn | 1.05 |
| winter | 1.06 |
| calm | 1.06 |
| dual-momentum | 1.10 |
| sectors | 1.09 |
| balanced | 1.08 |
| bitcoin | 0.55 |
