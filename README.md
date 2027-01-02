# Algotrader

Tests simple rules on ETFs before any money is involved. The backtests place no trades. A separate
bot can trade the combined account on Alpaca's paper account, which uses pretend money. The first two
rules use SPY, EFA, IEF, VNQ and GSG.

| Rule | What it holds | Result |
| --- | --- | --- |
| `trend` | 20% in each ETF whose month-end price is above its 10-month average, the rest in cash | [Failed](results/trend.md) |
| `strongest` | A third in each of the three ETFs with the best 12-month return, or cash in place of any that lost money | [Failed](results/strongest.md) |
| `trend-wide` | The `trend` rule with a fifteenth in each of 15 markets, listed in `config.py` | [Failed](results/trend-wide.md) |
| `dip` | SPY after its 2-day RSI falls below 10 while above its 200-day average, sold once above its 5-day average | [Failed](results/dip.md) |
| `month-turn` | SPY for the last trading day of each month and the first three of the next | [Failed](results/month-turn.md) |
| `winter` | SPY from November to April | [Failed](results/winter.md) |
| `calm` | SPY, with a smaller share after volatile months (15% yearly volatility target, no borrowing) | [Failed](results/calm.md) |
| `dual-momentum` | SPY or EFA, whichever rose more over 12 months, or bonds (AGG) while SPY trails cash | [Failed](results/dual-momentum.md) |
| `sectors` | The `strongest` rule on nine US sector ETFs | [Failed](results/sectors.md) |
| `balanced` | The first five ETFs, with bigger shares for the calmer ones over the past 12 months | [Failed](results/balanced.md) |
| `bitcoin` | Bitcoin while its month-end price is above its 10-month average, else cash | [Failed](results/bitcoin.md) |
| `combined` | All 11 rules in equal parts of one account, run with `algotrader combine` | [Failed](results/combined.md) |

The seven from `dip` to `balanced` are one batch. Their rules and settings were committed before any of them was run on
real prices, and each is judged against every version tried up to then.

## Run it

```
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export TIINGO_API_KEY=...      # free account at tiingo.com
algotrader download   # saves prices for the batch of seven to data/ and checks them
algotrader backtest   # writes a report per rule to results/, or name some with --rule trend dip
pytest
```

Prices stay in `data/`, which git ignores: Tiingo's terms do not allow redistributing them. Never
commit an API key.

## How the test works

- A decision uses prices up to one day and trades at the next trading day's close.
- Every ETF trade costs 0.05% of its value, and 0.20% in the cost check.
- Bitcoin trades cost 0.25%, and 1.00% in the cost check. The 20% limit on the worst fall does not
  apply to it, because it would be at most 10% of an account, but the limit of two-thirds of the
  benchmark's fall does.
- Uninvested money earns the return of BIL, a Treasury bill ETF, and nothing before BIL existed. The
  batch uses the Federal Reserve's 3-month Treasury bill rate instead, which reaches back to 1993.
- The benchmark holds the same ETFs equally, rebalanced monthly with the same costs.
- The pass marks are in `src/algotrader/config.py`. They were set before the first real run and
  must not be loosened afterwards.
- `combined` trades every day back to its targets. Bitcoin joins in June 2012, when its rule can first
  run. Its benchmark holds the same ETFs and Bitcoin in the same shares without any timing, and its
  nearby settings leave out one rule at a time. It reuses history that was already seen, so a pass
  would be weaker evidence than for a new rule.
- `results/trials.csv` lists every version tried. The more there are, the better the result must be
  to count as more than luck.
- Moves over 25% in a day stop the backtest until you have reviewed them. Three were confirmed as real
  market events and accepted for `trend-wide`: USO on March 9 and April 21, 2020 (oil crash) and SLV
  on January 30, 2026 (silver crash). Pass `--accept-data-problems` to run it.
- Bitcoin's early prices are rougher. Before 2019 Tiingo dates them a day later than Yahoo and
  Coinbase do, which delays a trade by a day but cannot reveal a future price. From late 2014 its
  prices otherwise agree with both. Its moves over 25% match known crashes and rallies, or fall in
  2011, before the test starts. The three missing days in January 2015 are the Bitstamp hack.

## Kalshi Bitcoin contracts

`algotrader/kalshi.py` asks whether a simple formula predicts Kalshi's 15-minute and hourly Bitcoin
contracts better than their own prices do. It [failed](results/kalshi.md). It only reads prices and
cannot place an order. `deploy/modal_kalshi.py` has the commands. Kalshi's API agreement limits storing
its data to supporting your own trading there, so prices stay in a Modal volume.

## Live Kalshi recording

`algotrader/kalshi_live.py` records the live order book, trades and settlement index of Kalshi's
15-minute Bitcoin contracts for four weeks. It has no code that
places orders.
[The plan](results/kalshi-live-plan.md) fixed the rule and pass marks before any data arrived.
`deploy/modal_kalshi_live.py` has the commands and the off switch.

## Paper trading

The `combined` rule failed its backtest. It is paper traded as an exception, to collect results on
prices nobody has seen. This does not count as a pass and does not open the way to real money.

- `algotrader/paper.py` fetches prices every trading morning and trades about 20 minutes before the
  close. It takes its targets from the backtest's own code and prices up to the day before.
- It sends ordinary market orders, then checks that they filled. Alpaca's paper accounts let most
  closing-auction orders expire, which happened on December 28, 2026.
- The paper address is fixed in the code. No setting reaches a real-money account.
- It stops before sending any order if prices are late, a new data problem appears, the targets add
  up to more than the account, or the account holds something it did not buy.
- Each order has one id a day, which Alpaca refuses to accept twice.
- `deploy/modal_paper.py` holds the schedule, the off switch and the commands. The keys live in a
  Modal secret named `algotrader`, never in this repository.
- ETF orders are whole shares, and Alpaca's paper accounts do not pay dividends, so results will
  differ a little from the backtest.
