# Kalshi Bitcoin contracts: FAIL

Settings fitted on July to September 2026, judged on October 1 to December 23 (85 days). The rules and
pass marks were committed before any prices were downloaded (`487a4a6`). The one-minute-late version
was added after looking at July to September only (`c465005`), and could only make passing harder.

**The market's own prices predict the result better than the formula does.** Every simulated way of
trading on the formula lost money or hardly traded. No live recorder is justified by this result.

| Check | 15-minute | Hourly |
| --- | --- | --- |
| Formula mixed with the market's price beats the market alone (t of 3 or more) | FAIL (-1.6) | FAIL (2.2) |
| A way of trading makes money (t of 3 or more, 300 fills, both halves positive) | FAIL | FAIL |

## Forecasts

Lower is better (log loss, average of daily averages).

| | 15-minute | Hourly |
| --- | --- | --- |
| Contracts judged | 7,969 | 5,655 |
| Market price | 0.4883 | 0.4610 |
| Formula alone | 0.5056 | 0.4732 |
| Mix of both | 0.4886 | 0.4605 |

## Simulated trading

Profit per $1 contract, held to the result, after fees.

| | 15-minute | Hourly |
| --- | --- | --- |
| Taking the quoted price | 2.1 cents, but only 19 fills (t 0.2) | no trades |
| Leaving orders, strict fills | -1.2 cents, 15,922 fills | -1.4 cents, 11,204 fills |
| Leaving orders, generous fills (for comparison) | -0.2 cents, 15,933 fills | -0.5 cents, 11,276 fills |

With Bitcoin prices one minute late, no trade took the quoted price, and leaving orders lost about the
same.

## What this does and does not show

- It tests a slow bot that sets its orders once a minute from a standard volatility formula. It says
  nothing about bots that react in milliseconds.
- Strict fills need a trade at a worse price than the order, so they are pessimistic. Generous fills
  count any trade at the order's price, so they are optimistic. Both lost money.
- Tiingo's Bitcoin prices blend several exchanges. Kalshi settles on the BRTI index. The gap was
  measured every 15 minutes and corrected.
- Tiingo's bars look up to half a minute ahead of their time stamps. That would flatter the formula,
  and it still lost.
- Hourly contracts are limited to the three strikes closest to the price when the hour started.
- October to December has now been seen. A new idea needs newer data for a fair test.
- `trials.csv` ranks daily strategies by Sharpe ratio, so this test is not in it. It is the thirteenth
  idea tried in this project, after eleven rules and their combination.
