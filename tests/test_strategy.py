import numpy as np
import pandas as pd
import pytest

from algotrader.config import ASSETS
from algotrader.strategy import (
    RULES,
    balanced_weights,
    calm_weights,
    dip_weights,
    dual_momentum_weights,
    last_scheduled_days,
    month_end_prices,
    month_turn_weights,
    rebalance_days,
    strongest_weights,
    trend_signal,
    winter_weights,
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
    cash, prices = prices[rule.cash], prices[list(rule.assets)]
    full = rule.weights(prices, rule.setting, cash)
    for removed in range(1, 101):
        shorter = rule.weights(prices.iloc[:-removed], rule.setting, cash.iloc[:-removed])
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
    weights = strongest_weights(prices, 1, cash=None)
    assert weights.iloc[0].isna().all()
    third = 1 / 3
    # February: B, C and A rose most. March: only C and E rose, so one share stays in cash.
    assert weights.iloc[1].tolist() == pytest.approx([third, third, third, 0, 0])
    assert weights.iloc[2].tolist() == pytest.approx([0, 0, third, 0, third])


def test_future_dividend_adjustment_does_not_change_decisions(prices):
    prices = prices[list(ASSETS)]
    pd.testing.assert_frame_equal(trend_signal(prices, 10), trend_signal(prices * 0.8, 10))


def test_dip_buys_the_day_after_a_drop_and_sells_the_day_after_the_rebound():
    days = pd.bdate_range("2020-01-01", periods=212)
    close = np.arange(100.0, 312.0)  # rises by 1 a day, so always above its averages
    close[205:207] = [300, 295]  # two sharp falls that stay above the 200-day average
    close[207:] = [294, 330, 331, 332, 333]
    weights = dip_weights(pd.DataFrame({"SPY": close}, index=days), 10, cash=None)["SPY"]
    # Day 206's fall takes the RSI below 10, day 207 trades. Day 208's rebound is sold on day 209.
    assert [int(w) for w in weights.loc[days[204] :]] == [0, 0, 0, 1, 1, 0, 0, 0]
    assert weights.first_valid_index() == days[200]


def test_month_turn_holds_the_last_day_and_first_three():
    days = pd.bdate_range("2021-01-01", "2021-03-31")
    prices = pd.DataFrame({"SPY": 1.0}, index=days)
    held = month_turn_weights(prices, 3, cash=None)["SPY"]
    february = held["2021-02"]
    # Bought at the second-to-last close, sold at the close of the third day.
    assert february[february == 1].index.day.tolist() == [1, 2, 25, 26]


def test_scheduled_month_ends_skip_holidays():
    days = pd.DatetimeIndex(["2021-05-27", "2021-05-28", "2024-03-27", "2024-03-28", "2024-11-27"])
    assert last_scheduled_days(days, 2).tolist() == [True, True, True, True, True]
    assert last_scheduled_days(days, 1).tolist() == [False, True, False, True, False]


def test_winter_holds_november_to_april():
    prices = pd.DataFrame({"SPY": 1.0}, index=pd.bdate_range("2020-01-01", "2021-01-31"))
    held = winter_weights(prices, 11, cash=None)["SPY"]
    assert held[held == 1].index.month.tolist() == [2, 3, 4, 11, 12, 1]


def test_calm_never_borrows_and_cuts_back_when_volatile():
    days = pd.bdate_range("2020-01-01", "2020-03-31")
    swing = np.where(days < "2020-02-01", 0.001, 0.03) * np.where(np.arange(len(days)) % 2, 1, -1)
    prices = pd.DataFrame({"SPY": 100 * np.cumprod(1 + swing)}, index=days)
    weights = calm_weights(prices, 15, cash=None)["SPY"]
    assert weights["2020-02-03"] == 1
    # 3% daily swings are about 49% a year, so the share is near (15 / 49) squared.
    assert weights["2020-03-02"] == pytest.approx(0.15**2 / (0.03**2 * 252), rel=0.1)


def test_dual_momentum_picks_the_best_stocks_or_bonds():
    days = pd.DatetimeIndex(["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-30", "2020-05-01"])
    prices = pd.DataFrame(
        {"SPY": [100, 110, 121, 121, 1.0], "EFA": [100, 105, 120, 150, 1.0], "AGG": 100.0},
        index=days,
    )
    cash = pd.Series([1.0, 1.01, 1.02, 1.03, 1.03], index=days)
    weights = dual_momentum_weights(prices, 1, cash)
    # SPY wins, then EFA wins, then SPY trails cash and bonds are held although EFA rose.
    assert weights.dropna().to_numpy().tolist() == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def test_balanced_is_fully_invested_and_favours_the_calmer_etf():
    rng = np.random.default_rng(0)
    days = pd.bdate_range("2020-01-01", periods=400)
    moves = rng.normal(0, [0.01, 0.02], size=(400, 2))
    prices = pd.DataFrame(np.cumprod(1 + moves, axis=0), index=days, columns=["A", "B"])
    weights = balanced_weights(prices, 6, cash=None).dropna()
    assert weights.sum(axis=1).to_numpy() == pytest.approx(1)
    assert weights["A"].mean() == pytest.approx(2 / 3, abs=0.03)
