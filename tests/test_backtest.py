import numpy as np
import pandas as pd
import pytest

from algotrader.backtest import simulate

DAYS = pd.DatetimeIndex(["2020-01-31", "2020-02-03", "2020-02-04", "2020-03-02", "2020-03-03"])


def test_hand_worked_example():
    prices = pd.DataFrame({"A": [100, 200, 220, 220, 110.0]}, index=DAYS)
    cash = pd.Series([1, 1, 1.01, 1.01, 1.01], index=DAYS)
    weights = pd.DataFrame({"A": [0.5, 0.0]}, index=DAYS[[1, 3]])
    result = simulate(prices, cash, weights, cost=0.01)

    # Bought at the close of Feb 3, so that day's doubling is missed; only the fee is paid.
    assert result.iloc[0] == pytest.approx(-0.005)
    # Half in A (+10%), half in cash (+1%).
    assert result.iloc[1] == pytest.approx(0.055)
    # Sold at the close of Mar 2. A had drifted to 0.55 / 1.055 of the account.
    assert result.iloc[2] == pytest.approx(-0.01 * 0.55 / 1.055)
    # Out of the market when A halves.
    assert result.iloc[3] == pytest.approx(0)


def test_holding_one_etf_without_costs_matches_its_price(prices):
    days = prices.index
    weights = pd.DataFrame({"SPY": 1.0}, index=days[days.to_period("M") != days[0].to_period("M")])
    weights = weights.groupby(weights.index.to_period("M")).head(1)
    result = simulate(prices, prices["BIL"], weights, cost=0)
    growth = prices["SPY"].iloc[-1] / prices.loc[weights.index[0], "SPY"]
    assert (1 + result).prod() == pytest.approx(growth)


def test_missing_prices_and_borrowing_are_refused():
    prices = pd.DataFrame({"A": [100, 101, np.nan, 103, 104.0]}, index=DAYS)
    cash = pd.Series(1.0, index=DAYS)
    with pytest.raises(ValueError, match="missing"):
        simulate(prices, cash, pd.DataFrame({"A": [1.0]}, index=DAYS[[1]]), 0)
    with pytest.raises(ValueError, match="at most 1"):
        simulate(prices.ffill(), cash, pd.DataFrame({"A": [1.5]}, index=DAYS[[1]]), 0)
