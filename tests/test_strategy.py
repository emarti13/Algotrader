import pandas as pd
import pytest

from algotrader.config import ASSETS
from algotrader.strategy import (
    RULES,
    month_end_prices,
    rebalance_days,
    strongest_weights,
    trend_signal,
)


def test_decision_uses_last_months_close_and_is_dated_next_day():
    days = pd.bdate_range("2020-01-01", "2020-03-31")
    prices = pd.DataFrame({"A": range(1, len(days) + 1)}, index=days, dtype=float)
    assert list(rebalance_days(days)) == [pd.Timestamp("2020-02-03"), pd.Timestamp("2020-03-02")]
    closes = month_end_prices(prices)["A"]
    assert closes["2020-02-03"] == prices.loc["2020-01-31", "A"]
    assert closes["2020-03-02"] == prices.loc["2020-02-28", "A"]


def test_signal_compares_close_with_average_including_that_close():
    days = pd.date_range("2020-01-31", periods=5, freq="ME")
    days = days.append(pd.DatetimeIndex(["2020-06-01"]))
    prices = pd.DataFrame({"A": [10, 10, 13, 10, 10.0, 99]}, index=days)
    signal = trend_signal(prices, 3)["A"]
    assert signal.isna().tolist() == [True, True, False, False, False]
    assert signal.dropna().tolist() == [1, 0, 0]


@pytest.mark.parametrize("name", RULES)
def test_removing_recent_days_never_changes_an_earlier_decision(prices, name):
    rule = RULES[name]
    prices = prices[list(rule.assets)]
    full = rule.weights(prices, rule.lookback)
    for removed in range(1, 101):
        shorter = rule.weights(prices.iloc[:-removed], rule.lookback)
        pd.testing.assert_frame_equal(shorter, full.loc[shorter.index], check_freq=False)


def test_strongest_holds_the_top_three_and_swaps_losers_for_cash():
    days = pd.DatetimeIndex(["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-01"])
    prices = pd.DataFrame(
        {
            "A": [100, 110, 90, 1.0],
            "B": [100, 120, 80, 1.0],
            "C": [100, 130, 131, 1.0],
            "D": [100, 105, 70, 1.0],
            "E": [100, 90, 95, 999.0],
        },
        index=days,
    )
    weights = strongest_weights(prices, 1)
    assert weights.iloc[0].isna().all()
    third = 1 / 3
    # February: B, C and A rose most. March: only C and E rose, so one share stays in cash.
    assert weights.iloc[1].tolist() == pytest.approx([third, third, third, 0, 0])
    assert weights.iloc[2].tolist() == pytest.approx([0, 0, third, 0, third])


def test_future_dividend_adjustment_does_not_change_decisions(prices):
    prices = prices[list(ASSETS)]
    pd.testing.assert_frame_equal(trend_signal(prices, 10), trend_signal(prices * 0.8, 10))
