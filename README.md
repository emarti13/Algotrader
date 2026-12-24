# Algotrader

Tests simple monthly rules on ETFs before any money is involved. It places no trades. The first two
rules use SPY, EFA, IEF, VNQ and GSG.

| Rule | What it holds | Result |
| --- | --- | --- |
| `trend` | 20% in each ETF whose month-end price is above its 10-month average, the rest in cash | [Failed](results/trend.md) |
| `strongest` | A third in each of the three ETFs with the best 12-month return, or cash in place of any that lost money | [Failed](results/strongest.md) |
| `trend-wide` | The `trend` rule with a fifteenth in each of 15 markets, listed in `config.py` | Not run yet |

## Run it

```
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export TIINGO_API_KEY=...      # free account at tiingo.com
algotrader download --rule trend-wide   # saves prices to data/ and checks them
algotrader backtest --rule trend-wide   # writes results/trend-wide.md
pytest
```

Prices stay in `data/`, which git ignores: Tiingo's terms do not allow redistributing them. Never
commit an API key.

## How the test works

- A decision uses prices up to the last day of a month and trades at the next trading day's close.
- Every ETF trade costs 0.05% of its value, and 0.20% in the cost check.
- Uninvested money earns the return of BIL, a Treasury bill ETF, and nothing before BIL existed.
- The benchmark holds the same ETFs equally, rebalanced monthly with the same costs.
- The pass marks are in `src/algotrader/config.py`. They were set before the first real run and
  must not be loosened afterwards.
- `results/trials.csv` lists every version tried. The more there are, the better the result must be
  to count as more than luck.
