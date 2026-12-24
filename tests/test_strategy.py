import pandas as pd

from algotrader.config import ASSETS
from algotrader.strategy import month_end_prices, rebalance_days, trend_signal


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


def test_removing_recent_days_never_changes_an_earlier_decision(prices):
    prices = prices[list(ASSETS)]
    full = trend_signal(prices, 10)
    for removed in range(1, 101):
        shorter = trend_signal(prices.iloc[:-removed], 10)
        pd.testing.assert_frame_equal(shorter, full.loc[shorter.index], check_freq=False)


def test_future_dividend_adjustment_does_not_change_decisions(prices):
    prices = prices[list(ASSETS)]
    pd.testing.assert_frame_equal(trend_signal(prices, 10), trend_signal(prices * 0.8, 10))
